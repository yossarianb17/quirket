"""Per-net copper graph from a `.kicad_pcb` file (M5 stage A).

Nodes are pads, vias, zone islands and junctions (track ends and points where a track end lands
on another track's interior). Edges are track segments (straight or arc) with their routed
length, plus zero-length links where copper overlaps: a track end inside a pad or via, or a pad,
via or track end inside a filled zone island on the same layer.

Vias are single nodes spanning their copper layers; their barrel length is added in stage D.
Lengths are in mm, as in the PCB file.
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field

from quirket.io.kicad_pcb import Pad, Pcb, Track, Via

SNAP = 1e-3  # mm: track ends closer than this are the same point
ZONE_TOL = 0.01  # mm: a fill vertex this close to pad or via copper touches it
T_TOL = 1e-3  # mm: a track end this close to another track's centre line joins it there


@dataclass
class Node:
    id: str
    kind: str  # pad | via | junction | zone
    x: float
    y: float
    layers: tuple[str, ...]
    ref: str = ""
    pin: str = ""


@dataclass
class Segment:
    """One piece of routed track between two nodes."""

    net: str
    layer: str
    width: float
    a: str  # node id
    b: str
    length: float
    x1: float
    y1: float
    x2: float
    y2: float
    mid: tuple[float, float] | None = None  # arcs only


@dataclass
class NetGraph:
    net: str
    nodes: dict[str, Node] = field(default_factory=dict)
    segments: list[Segment] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)  # zero-length copper overlaps

    @property
    def routed_length(self) -> float:
        """Total track length of the net (mm), as KiCad's length tools count routed copper."""
        return sum(s.length for s in self.segments)

    def pads(self) -> list[Node]:
        return [n for n in self.nodes.values() if n.kind == "pad"]

    def pad(self, ref: str, pin: str) -> Node:
        node = self.nodes.get(f"{ref}.{pin}")
        if node is None:
            raise KeyError(f"{self.net}: no pad {ref}.{pin}")
        return node

    def adjacency(self) -> dict[str, list[tuple[str, float]]]:
        adj: dict[str, list[tuple[str, float]]] = {k: [] for k in self.nodes}
        for s in self.segments:
            adj[s.a].append((s.b, s.length))
            adj[s.b].append((s.a, s.length))
        for a, b in self.links:
            adj[a].append((b, 0.0))
            adj[b].append((a, 0.0))
        return adj

    def components(self) -> list[set[str]]:
        """Connected groups of nodes. A fully routed net has exactly one."""
        adj, seen, out = self.adjacency(), set(), []
        for start in self.nodes:
            if start in seen:
                continue
            group, stack = set(), [start]
            while stack:
                n = stack.pop()
                if n in group:
                    continue
                group.add(n)
                stack.extend(m for m, _ in adj[n] if m not in group)
            seen |= group
            out.append(group)
        return out

    def path_length(self, a: str, b: str) -> float:
        """Shortest routed length between two nodes (mm); inf if they are not connected.

        Links through a zone island count as zero length, so on plane nets this is the track
        length to and from the plane, not a current path.
        """
        adj = self.adjacency()
        dist, heap = {a: 0.0}, [(0.0, a)]
        while heap:
            d, n = heapq.heappop(heap)
            if n == b:
                return d
            if d > dist.get(n, math.inf):
                continue
            for m, w in adj[n]:
                nd = d + w
                if nd < dist.get(m, math.inf):
                    dist[m] = nd
                    heapq.heappush(heap, (nd, m))
        return math.inf


def _copper_layers(names, copper: list[str]) -> tuple[str, ...]:
    out = []
    for name in names:
        if name in ("*.Cu", "F&B.Cu"):
            if name == "*.Cu":
                return tuple(copper)
            return tuple(x for x in copper if x in ("F.Cu", "B.Cu"))
        if name in copper:
            out.append(name)
    return tuple(out)


def _via_layers(v: Via, copper: list[str]) -> tuple[str, ...]:
    idx = [copper.index(x) for x in v.layers if x in copper]
    if not idx:
        return ()
    return tuple(copper[min(idx) : max(idx) + 1])


def _in_pad(p: Pad, x: float, y: float, tol: float = 1e-6) -> bool:
    """Is board point (x, y) inside the pad's copper (bounding shape for custom pads)?"""
    t = math.radians(p.angle)
    c, s = math.cos(t), math.sin(t)
    dx, dy = x - p.cx, y - p.cy
    lx, ly = c * dx - s * dy, s * dx + c * dy  # inverse of kicad_pcb.to_board
    if p.shape == "circle":
        return math.hypot(lx, ly) <= p.w / 2 + tol
    hw, hh = p.w / 2, p.h / 2
    if p.polygon:
        xs = [q[0] for q in p.polygon]
        ys = [q[1] for q in p.polygon]
        hw = max(hw, max(abs(v) for v in xs))
        hh = max(hh, max(abs(v) for v in ys))
    if p.shape == "oval":  # stadium: rectangle with round ends on the short sides
        r = min(hw, hh)
        ex, ey = max(abs(lx) - (hw - r), 0.0), max(abs(ly) - (hh - r), 0.0)
        return math.hypot(ex, ey) <= r + tol
    return abs(lx) <= hw + tol and abs(ly) <= hh + tol


def _in_poly(poly, x: float, y: float) -> bool:
    inside, n = False, len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def _touches(poly, n: Node, pads, vias, pad_of) -> bool:
    """Does node n's copper meet a zone island?

    True when its centre is inside the fill, or (pads and vias) when a fill vertex lies on or
    inside its copper: thermal-relief spokes end on the pad edge while the fill leaves a hole
    round the pad, so the centre test alone misses them.
    """
    if _in_poly(poly, n.x, n.y):
        return True
    if n.kind == "pad":
        p = next(q for q in pads if pad_of[id(q)] == n.id)
        return any(_in_pad(p, x, y, ZONE_TOL) for x, y in poly)
    if n.kind == "via":
        v = vias[int(n.id[3:])]
        r = v.size / 2 + ZONE_TOL
        return any(math.hypot(x - v.x, y - v.y) <= r for x, y in poly)
    return False


def _split_point(t: Track, x: float, y: float, tol: float = T_TOL) -> float | None:
    """Fraction along a straight track where (x, y) lands on its interior (within ``tol`` of
    its centre line), else None."""
    if t.mid is not None:
        return None  # arcs are only joined at their ends
    dx, dy = t.x2 - t.x1, t.y2 - t.y1
    l2 = dx * dx + dy * dy
    if l2 == 0:
        return None
    u = ((x - t.x1) * dx + (y - t.y1) * dy) / l2
    if u * math.sqrt(l2) <= SNAP or (1 - u) * math.sqrt(l2) <= SNAP:
        return None
    px, py = t.x1 + u * dx, t.y1 + u * dy
    return u if math.hypot(x - px, y - py) <= tol else None


def _crossing(t: Track, layers, p=None, via=None) -> float | None:
    """Fraction along a straight track where it runs across a pad or via of its net on its
    layer (the copper joins there, as in KiCad's connectivity), else None."""
    if t.layer not in layers:
        return None
    if via is not None:
        return _split_point(t, via.x, via.y, via.size / 2)
    u = _split_point(t, p.cx, p.cy, math.inf)
    if u is None:
        return None
    return u if _in_pad(p, t.x1 + u * (t.x2 - t.x1), t.y1 + u * (t.y2 - t.y1)) else None


def build_graph(pcb: Pcb, net: str) -> NetGraph:
    g = NetGraph(net)
    copper = pcb.copper
    pads = [p for f in pcb.footprints.values() for p in f.pads if p.net == net]
    pad_of: dict[int, str] = {}
    for p in pads:
        nid = f"{p.ref}.{p.number}"
        k = 1
        while nid in g.nodes:  # repeated pad numbers (e.g. several GND tabs)
            k += 1
            nid = f"{p.ref}.{p.number}#{k}"
        g.nodes[nid] = Node(nid, "pad", p.cx, p.cy, _copper_layers(p.layers, copper), p.ref,
                            p.number)
        pad_of[id(p)] = nid
    vias = [v for v in pcb.vias if v.net == net]
    for i, v in enumerate(vias):
        g.nodes[f"via{i}"] = Node(f"via{i}", "via", v.x, v.y, _via_layers(v, copper))

    tracks = [t for t in pcb.tracks if t.net == net and t.layer in copper]
    # Split straight tracks where another track's end lands on their interior (T junctions),
    # and where they run across a pad or via of the net (the copper joins there).
    ends = [(t.layer, x, y) for t in tracks for x, y in ((t.x1, t.y1), (t.x2, t.y2))]
    pieces: list[Track] = []
    for t in tracks:
        cross = [_crossing(t, g.nodes[pad_of[id(p)]].layers, p=p) for p in pads]
        cross += [_crossing(t, g.nodes[f"via{i}"].layers, via=v) for i, v in enumerate(vias)]
        cuts = sorted({u for ly, x, y in ends if ly == t.layer
                       for u in [_split_point(t, x, y)] if u is not None}
                      | {u for u in cross if u is not None})
        if not cuts:
            pieces.append(t)
            continue
        pts = [0.0, *cuts, 1.0]
        for u0, u1 in itertools.pairwise(pts):
            pieces.append(Track(t.net, t.layer, t.width,
                                t.x1 + u0 * (t.x2 - t.x1), t.y1 + u0 * (t.y2 - t.y1),
                                t.x1 + u1 * (t.x2 - t.x1), t.y1 + u1 * (t.y2 - t.y1)))

    # Junction nodes: one per distinct track end point per layer.
    points: dict[tuple[str, int, int], str] = {}

    def point(layer: str, x: float, y: float) -> str:
        key = (layer, round(x / SNAP), round(y / SNAP))
        nid = points.get(key)
        if nid is None:
            nid = f"j{len(points)}"
            points[key] = nid
            g.nodes[nid] = Node(nid, "junction", x, y, (layer,))
        return nid

    for t in pieces:
        a, b = point(t.layer, t.x1, t.y1), point(t.layer, t.x2, t.y2)
        g.segments.append(Segment(net, t.layer, t.width, a, b, t.length, t.x1, t.y1, t.x2, t.y2,
                                  t.mid))

    # Zero-length links where copper overlaps.
    junctions = [n for n in g.nodes.values() if n.kind == "junction"]
    for j in junctions:
        for p in pads:
            if j.layers[0] in g.nodes[pad_of[id(p)]].layers and _in_pad(p, j.x, j.y):
                g.links.append((j.id, pad_of[id(p)]))
        for i, v in enumerate(vias):
            near = math.hypot(j.x - v.x, j.y - v.y) <= v.size / 2 + 1e-6
            if near and j.layers[0] in g.nodes[f"via{i}"].layers:
                g.links.append((j.id, f"via{i}"))
    for i, v in enumerate(vias):  # a via in a pad (no track between them) joins that pad
        vl = set(g.nodes[f"via{i}"].layers)
        for p in pads:
            if vl & set(g.nodes[pad_of[id(p)]].layers) and _in_pad(p, v.x, v.y):
                g.links.append((f"via{i}", pad_of[id(p)]))
    zi = 0
    for z in (z for z in pcb.zones if z.net == net):
        for poly in z.polygons:
            zid = f"zone{zi}"
            zi += 1
            g.nodes[zid] = Node(zid, "zone", poly[0][0], poly[0][1], (z.layer,))
            for n in list(g.nodes.values()):
                if n.kind != "zone" and z.layer in n.layers and _touches(poly, n, pads, vias,
                                                                          pad_of):
                    g.links.append((n.id, zid))
    return g


def build_graphs(pcb: Pcb, nets=None) -> dict[str, NetGraph]:
    names = nets if nets is not None else sorted({n for n in pcb.nets.values() if n})
    return {n: build_graph(pcb, n) for n in names}


def check_connectivity(pcb: Pcb, nl) -> dict:
    """Quirket's copper connectivity against the design's own netlist (KiCad's): for each net
    with two or more pads on the board, the pieces its pads fall in (one when the copper joins
    them all), and every pin whose pad sits on another net in the PCB file.

    Returns ``{"checked": n, "split": {net: pieces}, "wrong_net": [(ref, pin, netlist net,
    pcb net)], "no_pad": [(ref, pin)]}``."""
    pad_net = {(f.ref, p.number): p.net for f in pcb.footprints.values() for p in f.pads}
    out = {"checked": 0, "split": {}, "wrong_net": [], "no_pad": []}
    for net, pins in nl.nets.items():
        for r, p in pins:
            if (r, p) not in pad_net:
                out["no_pad"].append((r, p))
            elif pad_net[(r, p)] != net:
                out["wrong_net"].append((r, p, net, pad_net[(r, p)]))
        g = build_graph(pcb, net)
        piece = {x: k for k, c in enumerate(g.components()) for x in c}
        ids = {n.id for n in g.nodes.values() if n.kind == "pad" and (n.ref, n.pin) in set(pins)}
        if len(ids) < 2:
            continue
        out["checked"] += 1
        k = len({piece[i] for i in ids})
        if k > 1:
            out["split"][net] = k
    return out
