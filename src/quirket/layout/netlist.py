"""Routed traces in the simulation netlist (M5 stage C, signal nets).

Off by default. A project turns it on per net with a ``[layout]`` table (see `LayoutOptions`).
For each chosen net:

1. Before the parts are bound, every component pin on the net gets its own net,
   ``NET@REF.PIN`` (`split_netlist`), so each pin lands on its own pad node.
2. The net's copper graph (`quirket.layout.graph`) is reduced to sections between pads and
   branch points: overlapping copper (track ends in pads, vias, zone islands) is one node, and a
   run of segments through plain junctions and vias is one section while its impedance stays
   within ``z_tol`` of the run's first segment. A step in impedance (a layer change from
   microstrip to stripline, a width change) starts a new section.
3. Each section becomes lumped RLC cells (series R and L, shunt C to ground, C split half to each
   end), as many as needed to keep each cell's delay at most ``cell_delay``. Per-metre values come
   from the stage B cross-section solver (`quirket.layout.stackup.line_params`); R is the DC
   resistance. A segment without a reference plane gets its R only and a note.
4. One pad keeps the bare net name, so supplies, fixtures and probes that attach by name still
   find it: a pad of a part without blocks (a header or connector) if there is one, else the
   first pin in natural order.

A net whose block pins are digital keeps its single node (digital nets carry levels, not
voltages); so does a net with no analog block pin. Ground and supply nets are left to the
power-net mesh (stage C, second half).

Decision: vault/Milestones/M5-layout/Decisions/Layout - traces in the netlist.md.
"""

from __future__ import annotations

import fnmatch
import itertools
import math
import re
from dataclasses import dataclass, field

import numpy as np

from quirket.core.block import Block
from quirket.io.kicad import Component, Netlist, net_name

SEP = "@"  # NET@REF.PIN: a pin's own node on a layout net
TIE_R = 1e-6  # ohm: ideal joins (unrouted pieces, pins with no pad on the board)


# options ------------------------------------------------------------------------------------------
@dataclass
class LayoutOptions:
    """The ``[layout]`` table of a quirket.toml.

    ``nets``: list of net names or shell patterns (``"TX*_P"``), or ``"all"`` for every routed
    net that is not ground or a supply. ``cell_delay``: largest delay of one lumped cell (s); the
    default 50 ps keeps cells short for edges down to about 0.5 ns. ``z_tol``: relative impedance
    change that starts a new section. ``power``: supply or plane nets (names, patterns or
    ``"all"``) modelled as their DC resistance between pins (`quirket.layout.plane`), with plane
    cells of at most ``plane_cell`` mm. ``coupling``: neighbouring traces of modelled nets get
    mutual C and L (`quirket.layout.coupling`) when their edge gap is at most ``couple_gap`` mm
    (default three times the trace's height over its nearest plane). ``vias``: signal vias as
    barrel R and L with pad capacitance (`quirket.layout.via`) instead of ideal joins.
    ``plane_ac``: the power nets' planes also as cavities over their ``plane_ref`` plane in AC
    (`quirket.layout.cavity`: plane capacitance, spreading inductance, resonances), on a grid
    of ``plane_ac_cell`` mm, with the power nets' tracks and vias carrying their inductance
    (``power_inductance``, default true: a far decoupling capacitor shows its mounting
    inductance); DC and transient keep the DC network. ``stackup``: a stackup
    file (:func:`quirket.layout.stackup.read_stackup_file`, relative to the project) used
    instead of the board file's (the one the fab confirmed; a board with none gets KiCad's
    default and a warning). ``mask_fill`` (conformal, fill or a fraction) and ``etch`` shape
    the solder mask and the tracks in cross-sections (:mod:`quirket.layout.stackup`).
    """

    nets: list[str] | str = field(default_factory=list)
    cell_delay: float = 50e-12
    z_tol: float = 0.05
    enabled: bool = True
    power: list[str] | str = field(default_factory=list)
    plane_cell: float = 0.1
    coupling: bool = False
    vias: bool = False
    couple_gap: float | None = None  # mm; default 3 times the trace's height over its plane
    plane_ac: bool = False
    plane_ref: str = "GND"
    plane_ac_cell: float = 1.0
    stackup: str | None = None  # a stackup file, over the board file's
    power_inductance: bool = True  # plane_ac: tracks and vias of power nets carry their L

    @classmethod
    def from_config(cls, cfg: dict | None) -> LayoutOptions | None:
        if not cfg:
            return None
        known = {"nets", "cell_delay", "z_tol", "enabled", "power", "plane_cell",
                 "coupling", "couple_gap", "vias", "plane_ac", "plane_ref", "plane_ac_cell",
                 "stackup", "mask_fill", "etch", "power_inductance"}
        bad = set(cfg) - known
        if bad:
            raise ValueError(f"[layout]: unknown keys {sorted(bad)}; known: {sorted(known)}")
        out = cls(nets=cfg.get("nets", []), cell_delay=float(cfg.get("cell_delay", 50e-12)),
                  z_tol=float(cfg.get("z_tol", 0.05)), enabled=bool(cfg.get("enabled", True)),
                  power=cfg.get("power", []), plane_cell=float(cfg.get("plane_cell", 0.1)),
                  coupling=bool(cfg.get("coupling", False)), vias=bool(cfg.get("vias", False)),
                  couple_gap=None if cfg.get("couple_gap") is None else float(cfg["couple_gap"]),
                  plane_ac=bool(cfg.get("plane_ac", False)),
                  plane_ref=str(cfg.get("plane_ref", "GND")),
                  plane_ac_cell=float(cfg.get("plane_ac_cell", 1.0)),
                  stackup=None if cfg.get("stackup") in (None, "") else str(cfg["stackup"]),
                  power_inductance=bool(cfg.get("power_inductance", True)))
        if not out.enabled or not (out.nets or out.power):
            return None
        return out

    def select(self, routed: list[str], exclude: set[str], pats=None) -> list[str]:
        """Quirket net names chosen from ``routed`` (ground and ``exclude`` never)."""
        pats = self.nets if pats is None else pats
        if isinstance(pats, str):
            pats = [pats]
        out = []
        for n in routed:
            if n == "GND" or n in exclude:
                continue
            if any(p == "all" or fnmatch.fnmatchcase(n, p) for p in pats):
                out.append(n)
        return out


# extraction -----------------------------------------------------------------------------------------
@dataclass
class Section:
    """A run of track between two nodes, with its totals (SI units, length in mm)."""

    a: str
    b: str
    length: float
    r: float
    l: float
    c: float
    segments: int
    layers: tuple[str, ...]
    path: list[dict] = field(default_factory=list)  # the segments in order from a to b
    cluster: tuple[int, int] | None = None  # (cluster id, position) when coupled (stage D)
    n_cells: int | None = None  # set by the coupling step so a cluster's cells line up

    @property
    def td(self) -> float:
        return math.sqrt(self.l * self.c)

    @property
    def z0(self) -> float:
        return math.sqrt(self.l / self.c) if self.c > 0 else float("nan")


@dataclass
class TraceModel:
    """One net's extracted trace network, node names already in circuit terms."""

    net: str  # Quirket net name (the home node)
    pin_nodes: dict[tuple[str, str], str]  # (ref, pin) -> node name
    sections: list[Section]
    ties: list[tuple[str, str]] = field(default_factory=list)  # ideal joins
    notes: list[str] = field(default_factory=list)
    shunts: list[tuple[str, float]] = field(default_factory=list)  # (node, F to GND): via pads

    @property
    def length(self) -> float:
        return sum(s.length for s in self.sections)

    @property
    def c_total(self) -> float:
        return sum(s.c for s in self.sections)

    def cell_nodes(self, k: int, cell_delay: float) -> list[str]:
        """Circuit nodes along section ``k`` in order a to b, as `TraceNetwork` makes them."""
        s = self.sections[k]
        n = s.n_cells or (max(1, math.ceil(s.td / cell_delay)) if s.c > 0 else 1)
        return [s.a, *(f"{self.net}~s{k}.{i}" for i in range(1, n)), s.b]

    def to_dict(self, cell_delay: float = 50e-12) -> dict:
        return {"net": self.net,
                "pin_nodes": {f"{r}.{p}": n for (r, p), n in self.pin_nodes.items()},
                "ties": [list(t) for t in self.ties], "notes": list(self.notes),
                "shunts": [[n, c] for n, c in self.shunts],
                "sections": [{"a": s.a, "b": s.b, "length_mm": s.length, "r_ohm": s.r,
                              "l_h": s.l, "c_f": s.c, "z0_ohm": None if s.c <= 0 else s.z0,
                              "delay_s": s.td, "layers": list(s.layers),
                              "nodes": self.cell_nodes(k, cell_delay), "segments": s.path}
                             for k, s in enumerate(self.sections)]}


def _natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]


class _UF:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def pin_node(net: str, ref: str, pin: str) -> str:
    return f"{net}{SEP}{ref}.{pin}"


def extract(graph, net: str, pins: list[tuple[str, str]], home: tuple[str, str], params,
            z_tol: float = 0.05, coupled: dict | None = None, vias=None) -> TraceModel:
    """Reduce ``graph`` (a `NetGraph`) to sections.

    ``net``: the Quirket net name. ``pins``: the netlist's (ref, pin) pairs on the net.
    ``home``: the pin whose node keeps the bare name. ``params(segment)``: `LineParams` per
    metre, or None when the segment has no reference plane. ``coupled``: id(segment) ->
    (cluster id, position) for pieces that run beside another net's (stage D); each stays a
    section of its own. ``vias``: a `quirket.layout.via.ViaModel`; each via then becomes one
    node per copper layer it connects, joined by barrel R and L, with its pad capacitance
    (stage D). Without it a via is an ideal join (stage C).
    """
    coupled = coupled or {}
    notes: list[str] = []
    uf = _UF()
    links = list(graph.links)
    via_edges, shunts = [], []
    if vias is not None:
        links, via_edges, shunts = _split_vias(graph, links, vias)
    for nid in graph.nodes:
        uf.find(nid)
    for a, b in links:
        uf.union(a, b)

    # Name each copper group: home first, then netlist pins, then other pads, in natural order.
    pads_by_pin: dict[tuple[str, str], list[str]] = {}
    for n in graph.nodes.values():
        if n.kind == "pad":
            pads_by_pin.setdefault((n.ref, n.pin), []).append(n.id)
    name: dict[str, str] = {}
    order = [home, *sorted((p for p in pins if p != home), key=lambda p: _natural(f"{p[0]}.{p[1]}"))]
    order += sorted((p for p in pads_by_pin if p not in set(pins)),
                    key=lambda p: _natural(f"{p[0]}.{p[1]}"))
    for ref, pin in order:
        for pid in pads_by_pin.get((ref, pin), []):
            g = uf.find(pid)
            if g not in name:
                name[g] = net if (ref, pin) == home else pin_node(net, ref, pin)
    k = 0
    for nid in sorted(graph.nodes, key=_natural):
        g = uf.find(nid)
        if g not in name:
            k += 1
            name[g] = f"{net}~{k}"

    # Segment edges between groups, with per-segment totals.
    edges = []
    no_plane = 0
    for s in graph.segments:
        ga, gb = uf.find(s.a), uf.find(s.b)
        if ga == gb:
            continue  # a track wholly inside one pad or zone island
        lp = params(s)
        m = s.length * 1e-3
        seg = {"layer": s.layer, "width_mm": s.width, "x1": s.x1, "y1": s.y1, "x2": s.x2,
               "y2": s.y2, "mid": list(s.mid) if s.mid else None, "length_mm": s.length}
        if lp is None:
            no_plane += 1
            seg.update(z0_ohm=None, delay_s_per_m=None, r_ohm_per_m=_r_dc(s))
            edges.append([ga, gb, s.length, m * _r_dc(s), 0.0, 0.0, 1, (s.layer,), None, [seg],
                          coupled.get(id(s))])
        else:
            seg.update(z0_ohm=lp.z0, delay_s_per_m=lp.delay, r_ohm_per_m=lp.r_dc)
            edges.append([ga, gb, s.length, m * lp.r_dc, m * lp.l, m * lp.c, 1, (s.layer,),
                          lp.z0, [seg], coupled.get(id(s))])
    if no_plane:
        notes.append(f"{no_plane} segment(s) without a reference plane: R only")
    for a, b, length, r, ind, info in via_edges:
        ga, gb = uf.find(a), uf.find(b)
        if ga != gb:
            edges.append([ga, gb, length, r, ind, 0.0, 1, tuple(info["layers"]), float("nan"),
                          [info], None])

    # Keep only copper connected to a pad; join pad-bearing pieces that the routing leaves apart.
    adj: dict[str, set[str]] = {}
    for e in edges:
        adj.setdefault(e[0], set()).add(e[1])
        adj.setdefault(e[1], set()).add(e[0])
    seen: set[str] = set()
    pieces = []
    groups = {uf.find(n) for n in graph.nodes}
    for g0 in sorted(groups, key=lambda g: _natural(name[g])):
        if g0 in seen:
            continue
        stack, comp = [g0], set()
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp.add(x)
            stack.extend(adj.get(x, ()))
        seen |= comp
        pieces.append(comp)
    pad_groups = {uf.find(pid) for ids in pads_by_pin.values() for pid in ids}
    keep = [p for p in pieces if p & pad_groups]
    dropped = sum(1 for p in pieces if not p & pad_groups and len(p) > 1)
    if dropped:
        notes.append(f"{dropped} copper piece(s) with no pad left out")
    keep_groups = set().union(*keep) if keep else set()
    edges = [e for e in edges if e[0] in keep_groups]
    ties = []
    home_group = next((uf.find(p) for p in pads_by_pin.get(home, [])), None)
    if len(keep) > 1:
        anchor = home_group if home_group is not None else next(iter(keep[0]))
        for p in keep:
            if anchor not in p:
                g = min(p & pad_groups, key=lambda g: _natural(name[g]))
                ties.append((name[anchor], name[g]))
        notes.append(f"not fully routed: {len(keep) - 1} piece(s) joined ideally")

    # Pins: their pad's group name; a pin with no pad on the board joins the home node.
    pin_nodes: dict[tuple[str, str], str] = {}
    for p in pins:
        ids = pads_by_pin.get(p)
        if not ids:
            pin_nodes[p] = net
            notes.append(f"{p[0]}.{p[1]} has no pad on the board: joined to {net} ideally")
            continue
        first = name[uf.find(ids[0])]
        pin_nodes[p] = first
        for pid in ids[1:]:  # repeated pad numbers in separate copper
            other = name[uf.find(pid)]
            if other != first:
                ties.append((first, other))
    # Groups that must stay nodes: pads, zones, branch points.
    fixed = {g for g in keep_groups if g in pad_groups}
    fixed |= {uf.find(n.id) for n in graph.nodes.values() if n.kind == "zone"}
    model = TraceModel(net, pin_nodes, _collapse(edges, fixed, name, z_tol), ties, notes)
    model.shunts = [(name[uf.find(n)], c) for n, c in shunts
                    if c > 0 and uf.find(n) in keep_groups]
    return model


def _split_vias(graph, links, vias):
    """Per-layer via nodes, barrel edges between the layers used, pad capacitance."""
    from quirket.layout.graph import Node

    used: dict[str, set[str]] = {}
    out = []
    for a, b in links:
        va, vb = graph.nodes[a].kind == "via", graph.nodes[b].kind == "via"
        if va == vb:
            out.append((a, b))
            continue
        v, o = (a, b) if va else (b, a)
        lays = [x for x in graph.nodes[o].layers if x in graph.nodes[v].layers]
        lay = lays[0] if lays else graph.nodes[v].layers[0]
        nid = f"{v}:{lay}"
        used.setdefault(v, set()).add(lay)
        out.append((nid, o))
    order = [x.name for x in vias.copper]
    edges, shunts = [], []
    for v, lays in used.items():
        nd = graph.nodes[v]
        for lay in lays:
            nid = f"{v}:{lay}"
            if nid not in graph.nodes:
                graph.nodes[nid] = Node(nid, "via", nd.x, nd.y, (lay,))
        i = int(v[3:])
        seq = sorted(lays, key=order.index)
        for la, lb in itertools.pairwise(seq):
            h, r, ind = vias.barrel(i, la, lb)
            edges.append((f"{v}:{la}", f"{v}:{lb}", h, r, ind,
                          {"via": v, "layer": "via", "layers": [la, lb], "x1": nd.x,
                           "y1": nd.y, "x2": nd.x, "y2": nd.y, "mid": None, "length_mm": h,
                           "drill_mm": vias.vias[i].drill, "z0_ohm": None,
                           "delay_s_per_m": None, "r_ohm_per_m": r / (h * 1e-3)}))
        if len(seq) > 1:
            c = vias.pad_capacitance(i, seq)
            shunts += [(f"{v}:{seq[0]}", c / 2), (f"{v}:{seq[-1]}", c / 2)]
    return out, edges, shunts


def _r_dc(s) -> float:
    from quirket.layout.stackup import RHO_CU

    return RHO_CU / (s.width * 1e-3 * 35e-6)  # no stackup known: 1 oz copper


def _collapse(edges, fixed, name, z_tol) -> list[Section]:
    """Merge chains through degree-2 groups whose neighbouring segments match in impedance."""
    alive = dict(enumerate(edges))
    at: dict[str, set[int]] = {}
    for i, e in alive.items():
        at.setdefault(e[0], set()).add(i)
        at.setdefault(e[1], set()).add(i)

    def close(z1, z2):
        if z1 is None or z2 is None:
            return z1 is None and z2 is None
        return abs(z1 - z2) <= z_tol * z1

    for g in sorted(at, key=lambda g: _natural(name[g])):
        if g in fixed or len(at[g]) != 2:
            continue
        i, j = sorted(at[g])
        ei, ej = alive[i], alive[j]
        oi = ei[1] if ei[0] == g else ei[0]
        oj = ej[1] if ej[0] == g else ej[0]
        if ei[10] is not None or ej[10] is not None:
            continue  # coupled pieces stay sections of their own
        if oi == oj or oi == g or oj == g or not close(ei[8], ej[8]):
            continue  # loops stay as they are; an impedance step keeps its node
        pi = ei[9] if ei[1] == g else _reverse(ei[9])  # oi -> g
        pj = ej[9] if ej[0] == g else _reverse(ej[9])  # g -> oj
        alive[i] = [oi, oj, ei[2] + ej[2], ei[3] + ej[3], ei[4] + ej[4], ei[5] + ej[5],
                    ei[6] + ej[6], tuple(dict.fromkeys(ei[7] + ej[7])), ei[8], pi + pj, None]
        del alive[j]
        at[oj].discard(j)
        at[oj].add(i)
        at[g] = set()
    return [Section(name[a], name[b], length, r, ind, c, nseg, layers, path, cluster=cl)
            for a, b, length, r, ind, c, nseg, layers, _z, path, cl in alive.values()]


def _reverse(path: list[dict]) -> list[dict]:
    """The same segments walked the other way (ends swapped)."""
    return [{**d, "x1": d["x2"], "y1": d["y2"], "x2": d["x1"], "y2": d["y1"]}
            for d in reversed(path)]


# netlist splitting and insertion ----------------------------------------------------------------------
def split_netlist(nl: Netlist, nets: set[str]) -> Netlist:
    """A copy of ``nl`` where each pin on a chosen net (Quirket names) has its own net."""
    comps = {}
    for ref, comp in nl.components.items():
        pins = {}
        for p, n in comp.pins.items():
            q = net_name(n)
            pins[p] = f"{n}{SEP}{ref}.{p}" if q in nets else n
        comps[ref] = Component(comp.ref, comp.value, comp.footprint, comp.lib, comp.part,
                               dict(comp.fields), pins)
    return Netlist(nl.source, comps, nl.nets, nl.comment)


class TraceNetwork(Block):
    """The extracted trace sections of one net, as lumped RLC cells (no pins of its own)."""

    def __init__(self, name: str, model: TraceModel, cell_delay: float = 50e-12):
        super().__init__(name)
        self.model, self.cell_delay = model, cell_delay

    def cells(self, s: Section) -> int:
        return max(1, math.ceil(s.td / self.cell_delay)) if s.c > 0 else 1

    def build(self, b):
        m = self.model
        for a, c in m.ties:
            b.resistor(a, c, TIE_R)
        for node, c in m.shunts:
            b.capacitor(node, "GND", c)
        for k, s in enumerate(m.sections):
            if s.cluster is not None:
                continue  # built by its CouplingNetwork
            nodes = m.cell_nodes(k, self.cell_delay)
            n = len(nodes) - 1
            for i in range(n):
                x, y = nodes[i], nodes[i + 1]
                if s.l > 0:
                    mid = f"{m.net}~s{k}.{i}r"
                    b.resistor(x, mid, max(s.r / n, TIE_R))
                    b.inductor(mid, y, s.l / n)
                else:
                    b.resistor(x, y, max(s.r / n, TIE_R))
                if s.c > 0:
                    b.capacitor(x, "GND", s.c / n / 2)
                    b.capacitor(y, "GND", s.c / n / 2)


def _plane_height(st, layer: str) -> float:
    """mm from a copper layer to its nearest neighbouring copper layer."""
    cu = [x for x in st.layers if x.kind == "copper"]
    lay = st.copper(layer)
    i = cu.index(lay)
    d = [abs(lay.z_top - cu[j].z_bot) for j in (i - 1,) if j >= 0]
    d += [abs(cu[j].z_top - lay.z_bot) for j in (i + 1,) if j < len(cu)]
    return min(d) if d else 0.2


def _same_way(a, b) -> bool:
    return (a.x2 - a.x1) * (b.x2 - b.x1) + (a.y2 - a.y1) * (b.y2 - b.y1) > 0


class CouplingNetwork(Block):
    """Coupled RLC cells of one cluster: each member's section, with mutual C between the
    members' nodes and mutual L (`CoupledInductors`) between their cells' inductors."""

    def __init__(self, name, cluster, members, cell_delay=50e-12):
        super().__init__(name)
        self.cluster, self.members, self.cell_delay = cluster, members, cell_delay

    def build(self, b):
        cl = self.cluster
        n = self.members[0][0].sections[self.members[0][1]].n_cells
        length = cl.length * 1e-3
        Lc = cl.params.l * length / n
        C = cl.params.c * length / n
        nodes = []
        for m, k, forward in self.members:
            ns = m.cell_nodes(k, self.cell_delay)
            nodes.append(ns if forward else ns[::-1])
        rows = C.sum(axis=1)
        for i in range(n):
            pairs = []
            for p, (m, k, _f) in enumerate(self.members):
                x, y = nodes[p][i], nodes[p][i + 1]
                mid = f"{m.net}~s{k}.{i}r"
                b.resistor(x, mid, max(cl.r[p] * length / n, TIE_R))
                pairs.append((mid, y))
            b.coupled_inductors(pairs, Lc)
            for end in (i, i + 1):
                for p in range(len(self.members)):
                    b.capacitor(nodes[p][end], "GND", rows[p] / 2)
                    for q in range(p + 1, len(self.members)):
                        b.capacitor(nodes[p][end], nodes[q][end], -C[p, q] / 2)


def _chord(p, ux: float, uy: float) -> float:
    """Length of the line through a pad's centre in board direction (ux, uy), in mm."""
    if p.shape == "circle":
        return p.w
    t = math.radians(p.angle)
    c, s = math.cos(t), math.sin(t)
    lx, ly = abs(c * ux - s * uy), abs(s * ux + c * uy)  # direction in the pad's own axes
    return min(p.w / lx if lx > 1e-12 else math.inf, p.h / ly if ly > 1e-12 else math.inf)


def crossed_pad_shunts(g, pcb, params) -> list[tuple[str, str, float]]:
    """Excess capacitance of pads a track runs across: [(ref, pin, F)].

    Over a pad the line is as wide as the pad, so its capacitance per metre there is that of a
    line of the pad's width; the track's own C over the pad's length is already in its
    section, so the pad adds (C'(pad width) - C'(track width)) x pad length, a shunt at the
    pad's node (the quasi-static model of a short wide section, good while the pad is a small
    fraction of a wavelength). Its lower inductance is left out. None where the track has no
    reference plane."""
    from dataclasses import replace

    pads = {(f.ref, q.number): q for f in pcb.footprints.values() for q in f.pads}
    segs_at: dict[str, list] = {}
    for sg in g.segments:
        segs_at.setdefault(sg.a, []).append(sg)
        segs_at.setdefault(sg.b, []).append(sg)
    out = []
    for a, b in g.links:
        j, pad = (a, b) if g.nodes[a].kind == "junction" else (b, a)
        if g.nodes[j].kind != "junction" or g.nodes[pad].kind != "pad":
            continue
        on = [sg for sg in segs_at.get(j, []) if sg.mid is None]
        if len(on) < 2:  # a track end in the pad, not a crossing
            continue
        sg = on[0]
        q = pads.get((g.nodes[pad].ref, g.nodes[pad].pin))
        n = math.hypot(sg.x2 - sg.x1, sg.y2 - sg.y1)
        if q is None or n == 0:
            continue
        ux, uy = (sg.x2 - sg.x1) / n, (sg.y2 - sg.y1) / n
        along, across = _chord(q, ux, uy), _chord(q, -uy, ux)
        if across <= sg.width:
            continue
        lt, lw = params(sg), params(replace(sg, width=across))
        if lt is None or lw is None:
            continue
        dc = (lw.c - lt.c) * along * 1e-3
        if dc > 0:
            out.append((g.nodes[pad].ref, g.nodes[pad].pin, dc))
    return out


def _why_pieces(pcb, net: str) -> str:
    """Why a net's copper in the file does not join all its pins: zones the file has not filled
    on the net, else routing the file leaves out."""
    zs = [z for z in getattr(pcb, "unfilled", []) if z.net == net]
    if zs:
        where = ", ".join(sorted({ly for z in zs for ly in z.layers}))
        return (f"{len(zs)} zone(s) of this net on {where} are not filled in the file; fill zones "
                "in KiCad and save")
    return "the file does not route it fully; every zone on it is filled"


@dataclass
class LayoutReport:
    """What the layout step did, per net (for the CLI, the viewer and validation notes)."""

    models: dict[str, TraceModel] = field(default_factory=dict)
    power: dict = field(default_factory=dict)  # net -> PowerModel
    skipped: dict[str, str] = field(default_factory=dict)  # net -> reason
    cell_delay: float = 50e-12
    clusters: list = field(default_factory=list)  # coupled stretches (stage D)
    findings: list = field(default_factory=list)  # return-path findings (stage D)
    unfilled: list = field(default_factory=list)  # zones the PCB file has not filled
    cavities: dict = field(default_factory=dict)  # net -> PlaneCavity ([layout] plane_ac)
    stackup_note: str = ""  # the stackup is not the board file's own (a default, a file)

    def warnings(self) -> list[str]:
        """What a result on this copper should say: zones missing from the file, nets the
        file leaves in pieces (joined ideally, or left as one node)."""
        out = [f"zone {z.name + ' ' if z.name else ''}of {z.net} on {', '.join(z.layers)} is not "
               "filled in the PCB file: its copper is missing (fill zones in KiCad and save)"
               for z in self.unfilled]
        out += [f"{q}: {n}" for q, m in self.models.items() for n in m.notes
                if n.startswith("not fully routed")]
        out += [f"{q}: left as one node: {why}" for q, why in self.skipped.items() if "pieces" in why]
        if "default" in self.stackup_note:
            out.append(self.stackup_note)
        return out

    def to_dict(self) -> dict:
        """Plain JSON for viewers: signal sections with ordered geometry and circuit nodes,
        power nets' pin nodes and resistors, and the nets left out with the reason.

        Each section's ``segments`` run from node ``a`` to node ``b`` (x1, y1 at the a end; board
        mm, y down; ``mid`` for arcs), and ``nodes`` are the circuit nodes along it in the same
        order, so a viewer can place each node's voltage along the copper.
        """
        return {"version": 1, "cell_delay_s": self.cell_delay,
                "nets": {n: m.to_dict(self.cell_delay) for n, m in self.models.items()},
                "power": {n: {"net": m.net,
                              "pin_nodes": {f"{r}.{p}": x for (r, p), x in m.pin_nodes.items()},
                              "resistors": [list(r) for r in m.resistors], "cells": m.cells,
                              "notes": list(m.notes)} for n, m in self.power.items()},
                "skipped": dict(self.skipped),
                "coupling": [{"id": c.id, "nets": c.nets, "layer": c.layer,
                              "length_mm": c.length, "offsets_mm": c.offsets,
                              "widths_mm": c.widths, "k_l": c.k_l(), "k_c": c.k_c(),
                              "pieces": [[p.x1, p.y1, p.x2, p.y2] for _n, p in c.members]}
                             for c in self.clusters],
                "findings": [f.to_dict() for f in self.findings],
                "unfilled_zones": [{"net": z.net, "layers": list(z.layers), "name": z.name}
                                   for z in self.unfilled],
                "warnings": self.warnings()}

    @property
    def power_nodes(self) -> set[str]:
        """Every node name of the power nets (rails for ties and pulls)."""
        return {n for m in self.power.values() for n in (m.net, *m.pin_nodes.values())}

    def table(self) -> str:
        rows = ["| net | sections | length mm | C pF | delay ps (longest) | notes |",
                "|---|---|---|---|---|---|"]
        for n, m in self.models.items():
            td = max((s.td for s in m.sections), default=0.0)
            rows.append(f"| {n} | {len(m.sections)} | {m.length:.1f} | {m.c_total * 1e12:.2f} | "
                        f"{td * 1e12:.0f} | {'; '.join(m.notes)} |")
        for n, m in self.power.items():
            rs = [m.resistance(m.net, x) for x in set(m.pin_nodes.values()) if x != m.net]
            rmax = max((r for r in rs if math.isfinite(r)), default=0.0)
            rows.append(f"| {n} (power) | {len(m.resistors)} resistors | - | - | - | largest pin "
                        f"resistance to {n}: {rmax * 1e3:.2f} mohm; {m.cells} plane cells; "
                        f"{'; '.join(m.notes)} |")
        for n, why in self.skipped.items():
            rows.append(f"| {n} | - | - | - | - | not modelled: {why} |")
        return "\n".join(rows)


class ResistorNetwork(Block):
    """A power net's reduced DC network: resistors between its pin nodes (no pins of its own)."""

    def __init__(self, name: str, model):
        super().__init__(name)
        self.model = model

    def build(self, b):
        for a, c, r in self.model.resistors:
            b.resistor(a, c, r)


def apply_layout(circuit, rows, nl: Netlist, pcb, chosen: list[str],
                 opts: LayoutOptions, stackup=None, cache: dict | None = None,
                 power: list[str] = ()) -> LayoutReport:
    """Insert trace networks for ``chosen`` nets into a circuit built from `split_netlist`.

    Block pins carry ``NET@REF.PIN`` nets; they are renamed to their pad's node (or back to the
    bare net when the net is not modelled).
    """
    from quirket.layout.graph import build_graph
    from quirket.layout.stackup import Stackup, cross_section, line_params

    st = stackup or Stackup.from_pcb(pcb)
    cache = {} if cache is None else cache
    report = LayoutReport(cell_delay=opts.cell_delay, unfilled=list(getattr(pcb, "unfilled", [])),
                          stackup_note=st.note)
    blockless = {r.ref for r in rows if not r.blocks}
    raw = {net_name(n): n for n in nl.nets}

    def params(seg):
        return line_params(st, cross_section(pcb, st, seg), cache) if st.layers else None

    # which block pins sit on which split net
    users: dict[str, list[tuple[Block, str, str]]] = {}
    for blk in circuit.blocks.values():
        pins = blk.pins()
        for pname, net in blk._nets.items():
            if SEP in net:
                base = net.split(SEP, 1)[0]
                users.setdefault(base, []).append((blk, pname, pins[pname].domain))

    for q in power:
        on = users.get(q, [])
        for blk, pname, d in on:
            if d == "digital":  # logic inputs strapped to the rail: tied by name later
                blk._nets[pname] = q
        on = [u for u in on if u[2] != "digital"]
        pins = sorted(nl.nets.get(raw.get(q, q), []), key=lambda p: _natural(f"{p[0]}.{p[1]}"))
        g = build_graph(pcb, raw.get(q, q)) if pins and on else None
        on_board = [p for p in pins if g is not None and any(
            n.kind == "pad" and (n.ref, n.pin) == p for n in g.nodes.values())]
        if not on_board:
            report.skipped[q] = "no analog pin with a pad on the board"
            for blk, pname, _d in on:
                blk._nets[pname] = q
            continue
        from quirket.layout.plane import extract_power

        home = next((p for p in on_board if p[0] in blockless), on_board[0])
        pm = extract_power(pcb, st, g, q, pins, home, h=opts.plane_cell)
        if pm.pieces() > 1:  # the netlist says one net; the copper in the file does not join it
            report.skipped[q] = (f"its copper in the PCB file comes in {pm.pieces()} pieces that "
                                 f"the netlist joins ({_why_pieces(pcb, raw.get(q, q))}); "
                                 "left as one node")
            for blk, pname, _d in on:
                blk._nets[pname] = q
            continue
        for blk, pname, _d in on:
            _base, pp = blk._nets[pname].split(SEP, 1)
            ref, pin = pp.split(".", 1)
            blk._nets[pname] = pm.pin_nodes.get((ref, pin), q)
        if opts.plane_ac:
            from quirket.layout.cavity import PlaneNetwork, extract_cavity

            cav = extract_cavity(pcb, st, g, q, pins, home, ref_net=opts.plane_ref,
                                 h=opts.plane_ac_cell, inductance=opts.power_inductance,
                                 cache=cache)
            pm.notes += [f"AC: {n}" for n in cav.notes]
            report.cavities[q] = cav
            circuit.add(PlaneNetwork(f"plane:{q}", pm, cav, opts.plane_ref))
        else:
            circuit.add(ResistorNetwork(f"plane:{q}", pm))
        report.power[q] = pm

    ready = {}
    for q in chosen:
        on = users.get(q, [])
        doms = {d for _b, _p, d in on}
        reason = None
        if "digital" in doms:
            reason = "digital pins (levels, no voltage to delay)"
        elif not doms & {"analog", "rf"}:
            reason = "no analog block pin"
        pins = sorted(((r, p) for r, p in nl.nets.get(raw.get(q, q), [])),
                      key=lambda p: _natural(f"{p[0]}.{p[1]}"))
        if reason is None and not pins:
            reason = "not in the netlist"
        if reason is None:
            g = build_graph(pcb, raw.get(q, q))
            on_board = [p for p in pins if any(n.kind == "pad" and (n.ref, n.pin) == p
                                               for n in g.nodes.values())]
            if not g.segments:
                reason = "no routed track"
            elif not on_board:
                reason = "no pad of the net on the board"
            else:
                home = next((p for p in on_board if p[0] in blockless), on_board[0])
        if reason is not None:
            report.skipped[q] = reason
            for blk, pname, _d in on:
                blk._nets[pname] = q
            continue
        ready[q] = (g, pins, home, on)

    clusters, tags = [], {}
    if opts.coupling and st.layers and len(ready) > 1:
        from quirket.layout.coupling import cluster_ok, cluster_params, find_couplings

        found = find_couplings({q: r[0] for q, r in ready.items()},
                               lambda layer: opts.couple_gap or 3 * _plane_height(st, layer))
        for cl in found:
            if not cluster_ok(pcb, st, cl):
                continue
            res = cluster_params(pcb, st, cl, cache)
            if np.any(np.linalg.eigvalsh(res.c) <= 0) or np.any(np.diag(res.l) <= 0):
                continue  # the solver found no usable reference: leave the pieces uncoupled
            clusters.append(cl)
            for pos, (_n, piece) in enumerate(cl.members):
                tags[id(piece)] = (cl.id, pos)

    for q, (g, pins, home, on) in ready.items():
        vm = None
        if opts.vias and st.layers:
            from quirket.layout.via import ViaModel

            vm = ViaModel(pcb, st, raw.get(q, q))
        model = extract(g, q, pins, home, params, opts.z_tol, coupled=tags, vias=vm)
        model.notes = [f"{n} ({_why_pieces(pcb, raw.get(q, q))})" if n.startswith("not fully routed")
                       else n for n in model.notes]
        model.shunts += [(model.pin_nodes[(ref, pin)], dc) for ref, pin, dc
                         in crossed_pad_shunts(g, pcb, params) if (ref, pin) in model.pin_nodes]
        for blk, pname, _d in on:
            base, pp = blk._nets[pname].split(SEP, 1)
            ref, pin = pp.split(".", 1)
            blk._nets[pname] = model.pin_nodes.get((ref, pin), q)
        report.models[q] = model

    for cl in clusters:
        found = []
        for pos, (net, piece) in enumerate(cl.members):
            m = report.models.get(net)
            k = next((i for i, s_ in enumerate(m.sections) if s_.cluster == (cl.id, pos)), None)
            found.append((m, k, piece))
        if any(k is None for _m, k, _p in found):  # a piece fell inside a pad: no coupling
            for m, k, _p in found:
                if k is not None:
                    m.sections[k].cluster = None
            continue
        L = cl.params.l
        n = max(1, max(math.ceil(math.sqrt(L[i, i] * cl.params.c[i, i]) * cl.length * 1e-3
                                 / opts.cell_delay) for i in range(len(found))))
        ref = cl.members[0][1]
        members = []
        for m, k, piece in found:
            m.sections[k].n_cells = n
            forward = _same_way(piece, ref)
            a_end = (piece.x1, piece.y1)
            # the section may run either way along its piece
            first = m.sections[k].path[0] if m.sections[k].path else None
            if first is not None and (first["x1"], first["y1"]) != a_end:
                forward = not forward
            members.append((m, k, forward))
        circuit.add(CouplingNetwork(f"couple:{cl.id}", cl, members, opts.cell_delay))
        report.clusters.append(cl)
    for q, m in report.models.items():
        circuit.add(TraceNetwork(f"trace:{q}", m, opts.cell_delay))
    if st.layers:  # return-path findings: information only, no circuit change
        from quirket.layout.findings import find_return_paths

        for q in report.models:
            report.findings += find_return_paths(pcb, build_graph(pcb, raw.get(q, q)), st)
    # nets split in the netlist but not chosen in the end (should not happen) go back
    for base, lst in users.items():
        if base not in chosen and base not in power:
            for blk, pname, _d in lst:
                blk._nets[pname] = base
    return report
