"""Return-path findings (M5 stage D): where a trace's return current has no easy path.

No circuit change; a list of markers for reports and the app's layout view:

* ``no_reference``: a segment with no plane above or below it at all.
* ``plane_gap``: a stretch of a segment whose reference plane has a gap under it (a split, a
  slot or a void), sampled every ``STEP`` mm; one finding per stretch, at its middle.
* ``ref_change_no_stitch``: a signal via joins segments whose reference planes differ, and no
  via of the plane net lies within ``stitch_max`` mm (the return current has to find its own
  way between the planes). When the two planes belong to different nets the text says so: the
  return then crosses through capacitance (decoupling), not a via.

Decision: vault/Milestones/M5-layout/Decisions/Layout - stage D plan.md.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from quirket.layout.graph import NetGraph
from quirket.layout.stackup import Stackup, _covered, cross_section

STEP = 0.25  # mm between samples along a segment
STITCH_MAX = 1.0  # mm


@dataclass
class Finding:
    kind: str
    net: str
    layer: str
    x: float
    y: float
    text: str
    length_mm: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def _plane_net(pcb, layer: str, x: float, y: float, exclude: str) -> str | None:
    from quirket.layout.graph import _in_poly

    for z in pcb.zones:
        if z.layer == layer and z.net != exclude:
            for poly in z.polygons:
                if _in_poly(poly, x, y):
                    return z.net
    return None


def find_return_paths(pcb, graph: NetGraph, st: Stackup | None = None,
                      stitch_max: float = STITCH_MAX) -> list[Finding]:
    st = st or Stackup.from_pcb(pcb)
    net = graph.net
    out: list[Finding] = []
    xs_of = {}
    # track ends in a pad or via: their clearance holes in the planes are not gaps
    at_hole = {o for a, b in graph.links for v, o in ((a, b), (b, a))
               if graph.nodes[v].kind in ("via", "pad")}
    for s in graph.segments:
        xs = cross_section(pcb, st, s)
        xs_of[id(s)] = xs
        if xs.kind == "none":
            mx, my = s.mid if s.mid else ((s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2)
            out.append(Finding("no_reference", net, s.layer, mx, my,
                               f"{s.length:.2f} mm on {s.layer} with no plane above or below",
                               s.length))
            continue
        if s.mid is not None:
            continue
        refs = [p for p in (xs.plane_above, xs.plane_below) if p]
        n = max(2, math.ceil(s.length / STEP) + 1)
        pts = [(s.x1 + f * (s.x2 - s.x1), s.y1 + f * (s.y2 - s.y1))
               for f in (k / (n - 1) for k in range(n))]
        # the nearer plane is the reference; a gap is where none of the planes is under it
        gap = [not any(_covered(pcb, p, x, y, exclude_net=net) for p in refs) for x, y in pts]
        run = []
        for k, g in enumerate([*gap, False]):
            if g:
                run.append(k)
            elif run:
                end_a = run[0] == 0 and s.a in at_hole
                end_b = run[-1] == n - 1 and s.b in at_hole
                if not (end_a or end_b):
                    a, b = pts[run[0]], pts[run[-1]]
                    length = math.hypot(b[0] - a[0], b[1] - a[1]) + s.length / (n - 1)
                    out.append(Finding(
                        "plane_gap", net, s.layer, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2,
                        f"about {length:.2f} mm of {s.layer} track over a gap in "
                        f"{' and '.join(refs)}", length))
                run = []

    # Signal vias that change the reference plane.
    seg_at: dict[str, list] = {}
    for s in graph.segments:
        seg_at.setdefault(s.a, []).append(s)
        seg_at.setdefault(s.b, []).append(s)
    vias = [v for v in pcb.vias if v.net == net]
    others = [v for v in pcb.vias if v.net != net]
    attached: dict[str, list] = {}
    for a, b in graph.links:
        for v, o in ((a, b), (b, a)):
            if graph.nodes[v].kind == "via" and graph.nodes[o].kind == "junction":
                attached.setdefault(v, []).extend(seg_at.get(o, []))
    for vid, segs in attached.items():
        v = vias[int(vid[3:])]
        planes = {}
        for s in segs:
            xs = xs_of[id(s)]
            ref = _nearest_plane(st, s.layer, xs)
            if ref:
                planes[s.layer] = ref
        refs = set(planes.values())
        if len(refs) < 2:
            continue
        nets = {p: _plane_net(pcb, p, v.x, v.y, net) or _near_plane_net(pcb, p, v, net)
                for p in refs}
        plane_nets = {n for n in nets.values() if n}
        stitched = any(o.net in plane_nets and math.hypot(o.x - v.x, o.y - v.y) <= stitch_max
                       for o in others)
        if stitched:
            continue
        desc = ", ".join(f"{p} ({nets[p] or '?'})" for p in sorted(refs))
        if len(plane_nets) > 1:
            text = (f"via changes reference from {desc}: planes of different nets, the return "
                    f"current crosses through capacitance")
        else:
            text = (f"via changes reference between {desc} with no "
                    f"{next(iter(plane_nets), 'plane')} via within {stitch_max:g} mm")
        out.append(Finding("ref_change_no_stitch", net, "via", v.x, v.y, text))
    return out


def _nearest_plane(st, layer, xs):
    cu = st.copper(layer)
    best, dist = None, math.inf
    for p in (xs.plane_above, xs.plane_below):
        if p:
            q = st.copper(p)
            d = abs((q.z_top + q.z_bot) / 2 - (cu.z_top + cu.z_bot) / 2)
            if d < dist:
                best, dist = p, d
    return best


def _near_plane_net(pcb, layer, v, net):
    """The net of fill around a via's clearance hole on ``layer`` (the hole itself is empty)."""
    for r in (v.size, v.size * 2, 1.0, 2.0):
        for k in range(8):
            a = k * math.pi / 4
            n = _plane_net(pcb, layer, v.x + r * math.cos(a), v.y + r * math.sin(a), net)
            if n:
                return n
    return None
