"""Coupling between neighbouring traces (M5 stage D).

`find_couplings` looks for straight segments of different nets on one layer that run parallel
(within ``ANG_TOL``), overlap along their length by at least ``min_len`` and have an edge gap of
at most ``max_gap``. Each such segment is cut at the ends of every overlap, and the cuts are
carried across coupled neighbours until they agree, so coupled pieces line up one to one. The
pieces that run side by side form a cluster; `cluster_params` solves the cluster's cross-section
(all its traces at once, `quirket.layout.xsection.solve_matrix`) for the per-metre Maxwell C and
L matrices. `quirket.layout.netlist` turns each cluster into coupled RLC cells.

Arcs are left uncoupled. Broadside coupling (traces stacked on adjacent layers) is not looked
for yet.

Decision: vault/Milestones/M5-layout/Decisions/Layout - stage D plan.md.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np

from quirket.layout.graph import Node, Segment

ANG_TOL = math.radians(2.0)  # segments this close to parallel can couple
MIN_LEN = 0.5  # mm of overlap
CUT_TOL = 1e-3  # mm: cuts closer than this are one


@dataclass
class Cluster:
    """Pieces of track that run side by side, one per conductor, ordered across the bundle."""

    id: int
    layer: str
    members: list[tuple[str, Segment]]  # (net, piece)
    offsets: list[float]  # mm along member 0's left normal (+ is the left of its direction)
    widths: list[float]
    length: float  # mm
    params: object = None  # MatrixResult, per metre
    r: list[float] = field(default_factory=list)  # ohm per metre, per member

    @property
    def nets(self) -> list[str]:
        return [n for n, _s in self.members]

    def k_l(self, i=0, j=1) -> float:
        L = self.params.l
        return float(L[i, j] / math.sqrt(L[i, i] * L[j, j]))

    def k_c(self, i=0, j=1) -> float:
        C = self.params.c
        return float(-C[i, j] / math.sqrt(C[i, i] * C[j, j]))


def _unit(s: Segment):
    dx, dy = s.x2 - s.x1, s.y2 - s.y1
    n = math.hypot(dx, dy)
    return dx / n, dy / n


def _t(s: Segment, x, y) -> float:
    ux, uy = _unit(s)
    return (x - s.x1) * ux + (y - s.y1) * uy


def _at(s: Segment, t: float):
    ux, uy = _unit(s)
    return s.x1 + t * ux, s.y1 + t * uy


def find_couplings(graphs: dict, max_gap, min_len: float = MIN_LEN) -> list[Cluster]:
    """Cut coupled segments in ``graphs`` (net -> NetGraph, changed in place) and return the
    clusters. ``max_gap(layer) -> mm`` is the largest edge-to-edge gap that counts."""
    segs = [(net, s) for net, g in graphs.items() for s in g.segments
            if s.mid is None and s.length > 0]
    by_layer: dict[str, list] = {}
    for item in segs:
        by_layer.setdefault(item[1].layer, []).append(item)

    pairs = []  # (i, j, overlap on i as (t0, t1)) with indices into segs
    index = {id(s): k for k, (_n, s) in enumerate(segs)}
    for layer, items in by_layer.items():
        gap_max = max_gap(layer)
        for (na, a), (nb, b) in itertools.combinations(items, 2):
            if na == nb:
                continue
            ua, ub = _unit(a), _unit(b)
            cross = ua[0] * ub[1] - ua[1] * ub[0]
            if abs(cross) > math.sin(ANG_TOL):
                continue
            # perpendicular distance of b's middle from a's line
            mx, my = (b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2
            d = ua[0] * (my - a.y1) - ua[1] * (mx - a.x1)
            gap = abs(d) - (a.width + b.width) / 2
            if gap <= 0 or gap > gap_max:
                continue
            t0, t1 = sorted((_t(a, b.x1, b.y1), _t(a, b.x2, b.y2)))
            lo, hi = max(0.0, t0), min(a.length, t1)
            if hi - lo < min_len:
                continue
            pairs.append((index[id(a)], index[id(b)], (lo, hi)))
    if not pairs:
        return []

    # Cuts in each segment's own parameter, carried across pairs until they agree.
    cuts: dict[int, set[float]] = {k: set() for k in range(len(segs))}

    def add(k, t):
        s = segs[k][1]
        if CUT_TOL < t < s.length - CUT_TOL and all(abs(t - c) > CUT_TOL for c in cuts[k]):
            cuts[k].add(t)
            return True
        return False

    for i, _j, (lo, hi) in pairs:
        add(i, lo)
        add(i, hi)
        a, b = segs[i][1], segs[_j][1]
        add(_j, _t(b, *_at(a, lo)))
        add(_j, _t(b, *_at(a, hi)))
    changed = True
    while changed:
        changed = False
        for i, j, (lo, hi) in pairs:
            a, b = segs[i][1], segs[j][1]
            for t in list(cuts[i]):
                if lo - CUT_TOL <= t <= hi + CUT_TOL:
                    changed |= add(j, _t(b, *_at(a, t)))
            for t in list(cuts[j]):
                ta = _t(a, *_at(b, t))
                if lo - CUT_TOL <= ta <= hi + CUT_TOL:
                    changed |= add(i, ta)

    # Split the segments in their graphs.
    pieces: dict[int, list[tuple[float, float, Segment]]] = {}
    n_new = 0
    for k, (net, s) in enumerate(segs):
        if not cuts[k]:
            pieces[k] = [(0.0, s.length, s)]
            continue
        g = graphs[net]
        ts = [0.0, *sorted(cuts[k]), s.length]
        ids = [s.a]
        for t in ts[1:-1]:
            n_new += 1
            nid = f"c{n_new}"
            while nid in g.nodes:
                n_new += 1
                nid = f"c{n_new}"
            x, y = _at(s, t)
            g.nodes[nid] = Node(nid, "junction", x, y, (s.layer,))
            ids.append(nid)
        ids.append(s.b)
        out = []
        for (t0, t1), (na, nb) in zip(itertools.pairwise(ts), itertools.pairwise(ids),
                                       strict=True):
            (x1, y1), (x2, y2) = _at(s, t0), _at(s, t1)
            out.append((t0, t1, Segment(s.net, s.layer, s.width, na, nb, t1 - t0,
                                        x1, y1, x2, y2)))
        g.segments[g.segments.index(s)] = out[0][2]
        g.segments.extend(p for _a, _b, p in out[1:])
        pieces[k] = out

    # Pair up pieces that run side by side; clusters are the connected groups.
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j, (lo, hi) in pairs:
        a, b = segs[i][1], segs[j][1]
        for pi, (t0, t1, _p) in enumerate(pieces[i]):
            tm = (t0 + t1) / 2
            if not lo <= tm <= hi:
                continue
            tb = _t(b, *_at(a, tm))
            pj = next((q for q, (u0, u1, _x) in enumerate(pieces[j]) if u0 <= tb <= u1), None)
            if pj is not None:
                ra, rb = find((i, pi)), find((j, pj))
                if ra != rb:
                    parent[rb] = ra
    groups: dict = {}
    for key in list(parent):
        groups.setdefault(find(key), []).append(key)
    clusters = []
    for members in groups.values():
        if len(members) < 2 or len({k for k, _p in members}) < len(members):
            continue  # a piece of one segment twice: cuts did not settle; leave it uncoupled
        k0, p0 = members[0]
        ref = pieces[k0][p0][2]
        ux, uy = _unit(ref)
        rows = []
        for k, p in members:
            piece = pieces[k][p][2]
            mx, my = (piece.x1 + piece.x2) / 2, (piece.y1 + piece.y2) / 2
            off = ux * (my - ref.y1) - uy * (mx - ref.x1)
            rows.append((off, segs[k][0], piece))
        rows.sort(key=lambda r: -r[0])
        length = float(np.mean([p.length for _o, _n, p in rows]))
        clusters.append(Cluster(len(clusters), ref.layer, [(n, p) for _o, n, p in rows],
                                [o for o, _n, _p in rows], [p.width for _o, _n, p in rows],
                                length))
    return clusters


def cluster_geometry(pcb, st, cl: Cluster):
    """Solver geometry of a cluster: its traces side by side over member 0's planes."""
    from quirket.layout.stackup import MM, CrossSection, cross_section, geometry
    from quirket.layout.xsection import Rect

    xss = [cross_section(pcb, st, p) for _n, p in cl.members]
    base = xss[0]
    # Side fill beyond the outermost traces (members are ordered from the left normal side).
    left, right = xss[0].gap_left, xss[-1].gap_right
    span = cl.offsets[0] - cl.offsets[-1] + (cl.widths[0] + cl.widths[-1]) / 2
    one = CrossSection(base.layer, span, base.kind, base.plane_above, base.plane_below,
                       left, right, base.coverage)
    geo = geometry(st, one)
    # replace the single wide strip by the traces; solver x runs opposite to the left normal
    strip = next(c for c in geo.conductors if c.v > 0)
    centre = (cl.offsets[0] + cl.widths[0] / 2 + cl.offsets[-1] - cl.widths[-1] / 2) / 2
    conds = [c for c in geo.conductors if c.v == 0]
    for i, (off, w) in enumerate(zip(cl.offsets, cl.widths, strict=True)):
        xc = -(off - centre)
        conds.append(Rect((xc - w / 2) * MM, strip.y0, (xc + w / 2) * MM, strip.y1, 1.0, i))
    geo.conductors = conds
    return geo, xss


def cluster_ok(pcb, st, cl: Cluster) -> bool:
    """Whether the cluster can be solved as one cross-section: every member has a reference
    plane, and the same planes (a pair that leaves its plane, or runs over two different ones,
    is left uncoupled)."""
    from quirket.layout.stackup import cross_section

    xss = [cross_section(pcb, st, p) for _n, p in cl.members]
    return all(x.kind != "none" and (x.kind, x.plane_above, x.plane_below)
               == (xss[0].kind, xss[0].plane_above, xss[0].plane_below) for x in xss)


def cluster_params(pcb, st, cl: Cluster, cache: dict | None = None):
    """Per-metre C and L matrices of a cluster (cached by its cross-section)."""
    from quirket.layout.stackup import MM, RHO_CU
    from quirket.layout.xsection import solve_matrix

    geo, xss = cluster_geometry(pcb, st, cl)
    key = ("cluster", cl.layer, tuple(round(w, 4) for w in cl.widths),
           tuple(round(o - cl.offsets[0], 4) for o in cl.offsets), xss[0].plane_above,
           xss[0].plane_below, None if xss[0].gap_left is None else round(xss[0].gap_left, 3),
           None if xss[-1].gap_right is None else round(xss[-1].gap_right, 3))
    if cache is not None and key in cache:
        res = cache[key]
    else:
        wmin = min(cl.widths) * MM
        h = min(abs(c.y1 - c.y0) for c in geo.conductors if c.v > 0) or wmin
        res = solve_matrix(geo, hmin=min(wmin, h) / 500, hmax=wmin / 4, ratio=1.15)
        if cache is not None:
            cache[key] = res
    cl.params = res
    t = st.copper(cl.layer).t
    cl.r = [RHO_CU / (w * t * MM * MM) for w in cl.widths]
    return res
