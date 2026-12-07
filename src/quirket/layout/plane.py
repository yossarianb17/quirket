"""DC resistance of a power net: tracks plus plane (zone) copper, reduced to its pins (M5 stage C).

A filled zone island becomes a grid of cells (sides at most ``h``, fitted to the
island's bounding box) whose centres lie in the fill;
neighbouring cells are joined by the sheet conductance t / rho. A pad or via touching the island
ties every cell centre inside its copper together with its own node, or the nearest cell when
none is inside (small vias, thermal-relief pads that reach the fill by spokes). Tracks are
rho L / (w t) between their ends. Vias are ideal joins between layers here; the AC plane model
(``inductance``, :mod:`quirket.layout.cavity`) splits them by layer with their barrel R and L
and gives each track its inductance over the reference plane.

The whole network is reduced (Kron) to the nodes that carry netlist pins: an exact DC
equivalent as resistors between every pair of pins. That keeps the circuit small however fine
the plane grid is.

Decision: vault/Milestones/M5-layout/Decisions/Layout - power nets.md.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

from quirket.layout.graph import _in_pad
from quirket.layout.netlist import _UF, _natural, pin_node
from quirket.layout.stackup import RHO_CU

G_REL_DROP = 1e-9  # pair conductances below this fraction of the largest are left out
FACE_SAMPLES = 8  # points per cell face for the part of it inside the fill
HALF_LINK = True  # links from a cell inside pad or via copper to one outside count half length


@dataclass
class PowerModel:
    net: str
    pin_nodes: dict[tuple[str, str], str]
    resistors: list[tuple[str, str, float]]
    notes: list[str] = field(default_factory=list)
    cells: int = 0

    def pieces(self) -> int:
        """How many pieces of copper the pin nodes fall in (1: the copper joins them all)."""
        nodes = set(self.pin_nodes.values()) | {x for r in self.resistors for x in r[:2]}
        seen, n = set(), 0
        for a in nodes:
            if a in seen:
                continue
            n += 1
            seen |= {a} | {b for b in nodes if b not in seen and math.isfinite(self.resistance(a, b))}
        return n

    def resistance(self, a: str, b: str) -> float:
        """Two-point resistance between pin nodes ``a`` and ``b`` of the reduced network;
        ``inf`` when the copper does not join them (a plane in pieces)."""
        if a == b:
            return 0.0
        nb: dict[str, set[str]] = {}
        for x, y, _r in self.resistors:
            nb.setdefault(x, set()).add(y)
            nb.setdefault(y, set()).add(x)
        piece, todo = {a}, [a]
        while todo:
            for y in nb.get(todo.pop(), ()):
                if y not in piece:
                    piece.add(y)
                    todo.append(y)
        if b not in piece:
            return math.inf
        names = sorted(piece)
        ix = {n: i for i, n in enumerate(names)}
        g = np.zeros((len(names), len(names)))
        for x, y, r in self.resistors:
            if x not in ix:
                continue
            i, j = ix[x], ix[y]
            g[i, i] += 1 / r
            g[j, j] += 1 / r
            g[i, j] -= 1 / r
            g[j, i] -= 1 / r
        keep = [i for i in range(len(names)) if i != ix[b]]
        rhs = np.zeros(len(names))
        rhs[ix[a]] = 1.0
        v = np.linalg.solve(g[np.ix_(keep, keep)], rhs[keep])
        return float(v[keep.index(ix[a])])


def _in_polygon(poly, xs, ys):
    """Even-odd point in polygon, vectorised over points."""
    inside = np.zeros(xs.shape, bool)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if y1 == y2:
            continue
        cond = (y1 > ys) != (y2 > ys)
        xc = x1 + (ys - y1) * (x2 - x1) / (y2 - y1)
        inside ^= cond & (xs < xc)
    return inside


def _grid(poly, h):
    """Cell centres filling the island's bounding box exactly (cells hx by hy, both <= h)."""
    px, py = np.array([p[0] for p in poly]), np.array([p[1] for p in poly])
    lx, ly = px.max() - px.min(), py.max() - py.min()
    nx, ny = max(1, math.ceil(lx / h - 1e-9)), max(1, math.ceil(ly / h - 1e-9))
    hx, hy = lx / nx, ly / ny
    gx, gy = np.meshgrid(px.min() + hx * (np.arange(nx) + 0.5),
                         py.min() + hy * (np.arange(ny) + 0.5), indexing="ij")
    return gx, gy, _in_polygon(poly, gx, gy), hx, hy


@dataclass
class _System:
    """A power net's full conductance network before reduction (also used by `plane_map`)."""

    G: object  # scipy CSR, n x n
    ports: list[int]
    port_name: dict[int, str]
    keep: np.ndarray
    pin_nodes: dict[tuple[str, str], str]
    notes: list[str]
    n_cells: int
    cell_to: np.ndarray  # cell -> system node
    cells: np.ndarray  # per cell: x, y, w, h (mm)
    cell_layer: list[str]  # per cell
    # every conductance of G: system nodes, siemens, and the cell (a end) for a plane link
    # (-1 for a track); the AC plane model (`quirket.layout.cavity`) adds L and C to them
    edge_a: np.ndarray = None
    edge_b: np.ndarray = None
    edge_g: np.ndarray = None
    edge_cell: np.ndarray = None
    edge_l: np.ndarray = None  # H of each track or via edge (``inductance``), 0 for the rest


def track_inductance(pcb, st, seg, cache: dict | None = None) -> float:
    """H of one track: its line inductance over the reference plane the 2D solver finds
    (:func:`quirket.layout.stackup.line_params`) times its length; with no plane, the partial
    self inductance of a flat bar (Grover: 2e-7 l (ln(2 l / (w + t)) + 1/2 + 0.2235 (w + t) / l))."""
    from quirket.layout.stackup import cross_section, line_params

    length = seg.length * 1e-3
    if length <= 0:
        return 0.0
    xs = cross_section(pcb, st, seg)
    lp = line_params(st, xs, cache) if xs.kind != "none" else None
    if lp is not None:
        return lp.l * length
    wt = (seg.width + st.copper(seg.layer).t) * 1e-3
    return 2e-7 * length * (math.log(2 * length / wt) + 0.5 + 0.2235 * wt / length)


def split_vias(pcb, st, graph):
    """A copy of ``graph`` with each via a node per copper layer it crosses
    (``via3@In1.Cu``), joined layer to layer by its barrel: (node, node, ohm, H) edges from
    :func:`quirket.layout.via.via_resistance` and ``via_inductance`` (Johnson and Graham) over
    the distance between the layers' mid-planes. Tracks, pads and zones join a via on their
    own layer (a through-hole pad on the via's top-most layer it shares)."""
    import copy

    from quirket.layout.graph import Node
    from quirket.layout.via import via_inductance, via_resistance

    cu = st.copper_names()
    vias = [v for v in pcb.vias if v.net == graph.net]
    g = copy.copy(graph)
    g.nodes = dict(graph.nodes)
    edges: list[tuple[str, str, float, float]] = []
    span: dict[str, list[str]] = {}
    for vid, n in graph.nodes.items():
        if n.kind != "via":
            continue
        idx = sorted(cu.index(x) for x in n.layers if x in cu)
        if not idx:
            continue
        layers = cu[idx[0]: idx[-1] + 1]
        span[vid] = layers
        del g.nodes[vid]
        for x in layers:
            g.nodes[f"{vid}@{x}"] = Node(f"{vid}@{x}", "via", n.x, n.y, (x,))
        v = vias[int(vid[3:])]
        for a, b in itertools.pairwise(layers):
            la, lb = st.copper(a), st.copper(b)
            hh = abs((lb.z_top + lb.z_bot) / 2 - (la.z_top + la.z_bot) / 2)
            edges.append((f"{vid}@{a}", f"{vid}@{b}", via_resistance(hh, v.drill),
                          via_inductance(hh, v.drill)))

    def at(vid, other):
        layers = span[vid]
        o = graph.nodes[other]
        hit = [x for x in layers if x in o.layers]
        return f"{vid}@{hit[0] if hit else layers[0]}"

    g.links = []
    for a, b in graph.links:
        if a in span and b in span:
            g.links.append((at(a, b), at(b, a)))
        elif a in span:
            g.links.append((at(a, b), b))
        elif b in span:
            g.links.append((a, at(b, a)))
        else:
            g.links.append((a, b))
    g.via_edges = edges
    return g


def extract_power(pcb, st, graph, net: str, pins: list[tuple[str, str]],
                  home: tuple[str, str], h: float = 0.25) -> PowerModel:
    """Reduce ``graph`` (a power net's `NetGraph`) to resistors between its pin nodes."""
    from scipy.sparse.linalg import splu

    sy = _assemble(pcb, st, graph, net, pins, home, h)
    G, ports, port_name, keep, n = sy.G, sy.ports, sy.port_name, sy.keep, sy.G.shape[0]
    pset = set(ports)
    internal = [i for i in range(n) if keep[i] and i not in pset]
    Gpp = G[ports][:, ports].toarray()
    if internal:
        Gii = G[internal][:, internal].tocsc()
        Gip = G[internal][:, ports].toarray()
        X = splu(Gii).solve(Gip)
        Gr = Gpp - G[ports][:, internal] @ X
    else:
        Gr = Gpp
    resistors = []
    gmax = float(np.max(-Gr[~np.eye(len(ports), dtype=bool)])) if len(ports) > 1 else 0.0
    for i in range(len(ports)):
        for j in range(i + 1, len(ports)):
            g = -Gr[i, j]
            if g > G_REL_DROP * gmax:
                resistors.append((port_name[ports[i]], port_name[ports[j]], 1.0 / g))
    return PowerModel(net, sy.pin_nodes, resistors, sy.notes, sy.n_cells)


def _assemble(pcb, st, graph, net, pins, home, h, inductance: bool = False,
              cache: dict | None = None) -> _System:
    """The full network. ``inductance``: vias split by layer with their barrels
    (:func:`split_vias`), and each track and via edge's inductance in ``edge_l``."""
    if inductance and st.layers:
        graph = split_vias(pcb, st, graph)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    notes: list[str] = []
    uf = _UF()
    for nid in graph.nodes:
        uf.find(nid)
    zones = {n for n, v in graph.nodes.items() if v.kind == "zone"}
    zone_links: dict[str, list[str]] = {z: [] for z in zones}
    for a, b in graph.links:
        if a in zones or b in zones:
            z, other = (a, b) if a in zones else (b, a)
            zone_links[z].append(other)
        else:
            uf.union(a, b)

    seg_edges: list[tuple[str, str, float]] = []  # (node, node, conductance)
    seg_l: list[float] = []  # H, with ``inductance``
    for s in graph.segments:
        t = st.copper(s.layer).t if st.layers else 0.035
        seg_edges.append((s.a, s.b, s.width * t * 1e-3 / (RHO_CU * s.length)))
        seg_l.append(track_inductance(pcb, st, s, cache) if inductance and st.layers else 0.0)
    for a, b, r, ind in getattr(graph, "via_edges", ()):
        seg_edges.append((a, b, 1.0 / r))
        seg_l.append(ind)

    # Zone islands as grids: cell edges as integer arrays, cells tied to pads and vias.
    pads = {f"{p.ref}.{p.number}": p for f in pcb.footprints.values() for p in f.pads
            if p.net == graph.net}
    vias = [v for v in pcb.vias if v.net == graph.net]
    polys = [(z, poly) for z in pcb.zones if z.net == graph.net for poly in z.polygons]
    cell_a, cell_b, cell_g = [], [], []
    geo, geo_layer = [], []
    tied: list[tuple[str, int]] = []  # (graph node, global cell index)
    edge_cells: set[int] = set()  # cells whose centre lies inside pad or via copper
    n_cells = 0
    for zid in sorted(zones, key=_natural):
        z, poly = polys[int(zid[4:])]
        t = st.copper(z.layer).t if st.layers else 0.035
        g_sheet = t * 1e-3 / RHO_CU  # siemens per square
        gx, gy, inside, hx, hy = _grid(poly, h)
        # Cut faces: each face between neighbouring cells conducts in proportion to the part of
        # it inside the fill (FACE_SAMPLES points), so a slanted edge is not a staircase.
        fracs = []
        for di in (1, 0):
            dj = 1 - di
            fx = gx[: gx.shape[0] - di, : gx.shape[1] - dj] + di * hx / 2
            fy = gy[: gy.shape[0] - di, : gy.shape[1] - dj] + dj * hy / 2
            u = (np.arange(FACE_SAMPLES) + 0.5) / FACE_SAMPLES - 0.5
            sx = fx[..., None] + (0 if di else hx) * u
            sy = fy[..., None] + (hy if di else 0) * u
            fracs.append(_in_polygon(poly, sx, sy).mean(axis=-1))
        active = inside.copy()
        for (di, dj), fr in zip(((1, 0), (0, 1)), fracs, strict=True):
            on = fr > 0
            active[: active.shape[0] - di, : active.shape[1] - dj] |= on
            active[di:, dj:] |= on
        inside = active
        idx = -np.ones(inside.shape, int)
        idx[inside] = n_cells + np.arange(int(inside.sum()))
        for (di, dj), fr in zip(((1, 0), (0, 1)), fracs, strict=True):
            a = idx[: idx.shape[0] - di, : idx.shape[1] - dj]
            b = idx[di:, dj:]
            m = (a >= 0) & (b >= 0) & (fr > 0)
            cell_a.append(a[m])
            cell_b.append(b[m])
            aspect = hy / hx if di else hx / hy  # link across a cell face
            cell_g.append(g_sheet * aspect * fr[m])
        cx, cy = gx[inside], gy[inside]
        geo.append(np.column_stack([cx, cy, np.full(len(cx), hx), np.full(len(cx), hy)]))
        geo_layer += [z.layer] * len(cx)
        for node in zone_links[zid]:
            nd = graph.nodes[node]
            if nd.kind == "pad":
                p = pads.get(node.split("#")[0])
                near = np.flatnonzero((np.abs(cx - nd.x) < 10) & (np.abs(cy - nd.y) < 10))
                hit = near[[_in_pad(p, cx[i], cy[i]) for i in near]] if p is not None and \
                    len(near) else np.array([], int)
            else:
                v = vias[int(node[3:].split("@")[0])]
                hit = np.flatnonzero(np.hypot(cx - v.x, cy - v.y) <= v.size / 2)
            if len(hit):
                edge_cells.update(n_cells + int(i) for i in hit)
            elif len(cx):
                hit = [int(np.argmin(np.hypot(cx - nd.x, cy - nd.y)))]
            tied += [(node, n_cells + int(i)) for i in hit]
        n_cells += int(inside.sum())
        if not zone_links[zid]:
            notes.append(f"{zid} ({z.layer}) touches no pad or via")
    # a cell tied to two nodes joins them
    first: dict[int, str] = {}
    for node, c in tied:
        if c in first:
            uf.union(first[c], node)
        else:
            first[c] = node

    # Port groups.
    pads_by_pin: dict[tuple[str, str], list[str]] = {}
    for n in graph.nodes.values():
        if n.kind == "pad":
            pads_by_pin.setdefault((n.ref, n.pin), []).append(n.id)
    name: dict[str, str] = {}
    order = [home, *sorted((p for p in pins if p != home),
                           key=lambda p: _natural(f"{p[0]}.{p[1]}"))]
    for ref, pin in order:
        for pid in pads_by_pin.get((ref, pin), []):
            g = uf.find(pid)
            if g not in name:
                name[g] = net if (ref, pin) == home else pin_node(net, ref, pin)
    pin_nodes: dict[tuple[str, str], str] = {}
    for p in pins:
        ids = pads_by_pin.get(p)
        if not ids:
            pin_nodes[p] = net
            notes.append(f"{p[0]}.{p[1]} has no pad on the board: joined to {net} ideally")
        else:
            pin_nodes[p] = name[uf.find(ids[0])]

    # Assemble the conductance matrix: graph groups first, then untied cells.
    groups: dict[str, int] = {}

    def gi(x):
        r = uf.find(x)
        if r not in groups:
            groups[r] = len(groups)
        return groups[r]

    for r in name:
        gi(r)
    rows, cols, vals = [], [], []
    for a, b, g in seg_edges:
        rows.append(gi(a))
        cols.append(gi(b))
        vals.append(g)
    cell_to = np.full(n_cells, -1)
    for node, c in tied:
        cell_to[c] = gi(node)
    for nid in graph.nodes:
        if nid not in zones:
            gi(nid)
    n_graph = len(groups)
    free = cell_to < 0
    cell_to[free] = n_graph + np.arange(int(free.sum()))
    n = n_graph + int(free.sum())
    raw_a = np.concatenate(cell_a) if cell_a else np.array([], int)
    raw_b = np.concatenate(cell_b) if cell_b else np.array([], int)
    cg = np.concatenate(cell_g) if cell_g else np.array([])
    # The copper edge of a pad or via lies about half way between a cell inside it and the
    # next cell out, so that link is half as long: twice the conductance. Without this the
    # contact adds half a cell of plane at each pin (a first-order error in h).
    inside = np.zeros(n_cells, bool)
    inside[list(edge_cells)] = True
    if len(cg) and HALF_LINK:
        cg = np.where(inside[raw_a] ^ inside[raw_b], 2 * cg, cg)
    ca, cb = cell_to[raw_a], cell_to[raw_b]
    ea = np.concatenate([np.array(rows, int), ca])
    eb = np.concatenate([np.array(cols, int), cb])
    eg = np.concatenate([np.array(vals, float), cg])
    ec = np.concatenate([np.full(len(rows), -1, int), raw_a])
    el = np.concatenate([np.array(seg_l, float), np.zeros(len(cg))])
    m = ea != eb
    ea, eb, eg, ec, el = ea[m], eb[m], eg[m], ec[m], el[m]
    rows = np.concatenate([ea, eb, ea, eb])
    cols = np.concatenate([ea, eb, eb, ea])
    vals = np.concatenate([eg, eg, -eg, -eg])
    G = coo_matrix((vals, (rows, cols)), shape=(n, n)).tocsr()
    ports = sorted({groups[r] for r in name})
    port_name = {groups[r]: nm for r, nm in name.items()}
    _n, lab = connected_components(G != 0, directed=False)
    port_labels = {lab[p] for p in ports}
    pieces = len(port_labels)
    keep = np.array([lab[i] in port_labels for i in range(n)])
    if (~keep).any():
        notes.append(f"{int((~keep).sum())} copper node(s) with no pin left out")
    if pieces > 1:
        notes.append(f"not connected in copper: {pieces} pieces (each reduced on its own)")
    cells = np.concatenate(geo) if geo else np.zeros((0, 4))
    return _System(G, ports, port_name, keep, pin_nodes, notes, n_cells, cell_to, cells,
                   geo_layer, ea, eb, eg, ec, el)


_MAP_CACHE: dict = {}


def plane_map(pcb, model: PowerModel, pin_volts: dict[str, float], h: float = 0.25,
              stackup=None) -> dict:
    """Voltage of every plane cell of ``model.net`` with its pin nodes held at ``pin_volts``.

    For drawing a drop map: ``pin_volts`` maps the names in ``model.pin_nodes`` (and the net's
    own name, the supply entry) to volts, for example read from a result at one time. Pin nodes
    left out float (no current in or out). Returns ``{"net", "h", "layers", "cells": [[x, y, w,
    h, V, layer index], ...]}`` in board mm, y down. The grid and its factorisation are cached
    per (board, net, h, held pins), so repeated calls at new times only back-substitute.
    """
    from scipy.sparse.linalg import splu

    from quirket.layout.graph import build_graph
    from quirket.layout.stackup import Stackup

    held = tuple(sorted(n for n in pin_volts if n in set(model.pin_nodes.values()) | {model.net}))
    key = (id(pcb), model.net, float(h), held)
    hit = _MAP_CACHE.get(key)
    if hit is None:
        st = stackup or Stackup.from_pcb(pcb)
        raw = next((n for n in pcb.nets.values() if n and n.lstrip("/") == model.net),
                   model.net)
        g = build_graph(pcb, raw)
        pins = list(model.pin_nodes)
        home = next((p for p, n in model.pin_nodes.items() if n == model.net), pins[0])
        sy = _assemble(pcb, st, g, model.net, pins, home, h)
        name_to = {nm: i for i, nm in sy.port_name.items()}
        fixed = [name_to[n] for n in held if n in name_to]
        fset = set(fixed)
        from scipy.sparse.csgraph import connected_components

        _n, lab = connected_components(sy.G != 0, directed=False)
        live = {lab[i] for i in fixed}  # copper with no held pin floats: left out
        free = [i for i in range(sy.G.shape[0]) if lab[i] in live and i not in fset]
        lu = splu(sy.G[free][:, free].tocsc()) if free else None
        hit = (sy, name_to, fixed, free, lu, sy.G[free][:, fixed].tocsc() if free else None)
        if len(_MAP_CACHE) > 8:
            _MAP_CACHE.pop(next(iter(_MAP_CACHE)))
        _MAP_CACHE[key] = hit
    sy, name_to, fixed, free, lu, Gfx = hit
    v = np.full(sy.G.shape[0], np.nan)
    vf = np.array([pin_volts[n] for n in held if n in name_to], float)
    v[fixed] = vf
    if free:
        v[free] = lu.solve(-(Gfx @ vf)) if len(vf) else 0.0
    layers = sorted(set(sy.cell_layer))
    li = {x: i for i, x in enumerate(layers)}
    vc = v[sy.cell_to]
    cells = [[float(x), float(y), float(w), float(hh), float(val), li[ly]]
             for (x, y, w, hh), val, ly in zip(sy.cells, vc, sy.cell_layer, strict=True)
             if not math.isnan(val)]
    return {"net": model.net, "h": h, "layers": layers, "cells": cells}
