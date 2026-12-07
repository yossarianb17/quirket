"""Power planes in the frequency domain: a supply net's copper over its reference plane as a
cavity, so a PDN check sees plane resonances and the plane between decaps and loads.

The DC model of a power net (:mod:`quirket.layout.plane`: a grid of cells, tracks, pads and vias
tied in) gains, for each plane cell over a reference plane (the nearest copper layer above or
below whose fill of ``ref_net`` covers the cell's centre):

* a capacitance to the reference, ``eps0 A / sum(t_i / er_i)`` over the dielectrics between,
  with their loss tangent (thickness-weighted);
* on each link to a neighbouring cell, the parallel-plate inductance ``mu0 d`` per square
  (``d`` the separation) in series with both planes' surface impedance per square,
  ``rho k coth(k t)`` with ``k = (1 + j) / delta``: the DC sheet resistance at low frequency and
  the skin effect above it (``skin=False``: DC sheet resistance only).

Tracks carry their resistance and their inductance over the reference plane the 2D solver finds
(:func:`quirket.layout.plane.track_inductance`), and vias are split by layer, joined by their
barrel resistance and inductance (:func:`quirket.layout.plane.split_vias`), so a decoupling
capacitor's mounting (pad, track, via) shows at a pin and grows with its distance
(``inductance=False``: tracks resistive and vias ideal, the earlier model). The reference plane
is the ground node (its own spreading is in the per-square impedance, not as a second grid). Cells with no reference plane
carry no capacitance and no plane inductance. At every frequency the network is reduced to the
pin nodes (sparse LU, cached per frequency): :class:`PlaneCavity` gives that admittance
(``y``), the impedance between pins (``z``), and the lossless cavity modes (``resonances``,
from the grid's L and C: for a rectangle they approach ``c / (2 sqrt(er)) sqrt((m/a)^2 +
(n/b)^2)``). :class:`PlaneElement` puts it in a circuit: its DC resistances in DC and transient
(the same network as the DC model) and the full cavity in AC, so ``quirket.pdn.impedance`` at a
rail includes the plane. A project turns it on with ``[layout] plane_ac = true``
(``plane_ref``: the reference net, default GND).
Decision: vault/Milestones/M8-mixed-signal/Decisions/PDN - plane cavity.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from quirket.core import elements as E
from quirket.core.block import Block
from quirket.layout.plane import _in_polygon
from quirket.layout.stackup import RHO_CU

MU0 = 4e-7 * math.pi
EPS0 = 8.8541878128e-12


def surface_z(f, t_m: float, rho: float = RHO_CU):
    """Surface impedance per square (ohm) of a conductor sheet ``t_m`` thick carrying current
    on one face: ``rho k coth(k t)``, ``k = (1 + j) / delta``."""
    f = np.asarray(f, dtype=float)
    delta = np.sqrt(rho / (np.pi * np.maximum(f, 1e-30) * MU0))
    k = (1 + 1j) / delta
    x = k * t_m
    with np.errstate(over="ignore", invalid="ignore"):
        coth = np.where(np.abs(x) < 1e-3, 1 / x + x / 3, 1 / np.tanh(x))
    out = rho * k * coth
    return np.where(f <= 0, rho / t_m, out)


def _ref_planes(pcb, st, layers, cells, ref_net):
    """Per cell: (separation m, sum t/er m, thickness-weighted tan d, reference layer thickness
    m) to the nearest reference plane above or below, or NaN without one."""
    n = len(cells)
    d = np.full(n, np.nan)
    d_er = np.full(n, np.nan)
    tand = np.zeros(n)
    t_ref = np.full(n, np.nan)
    cu = [x for x in st.layers if x.kind == "copper"]
    order = {x.name: i for i, x in enumerate(cu)}
    zones = {}
    for z in pcb.zones:
        if z.net == ref_net:
            zones.setdefault(z.layer, []).extend(z.polygons)
    for lay in set(layers):
        sel = np.flatnonzero(np.array(layers) == lay)
        if lay not in order:
            continue
        i0 = order[lay]
        xs, ys = cells[sel, 0], cells[sel, 1]
        found = np.zeros(sel.size, bool)
        for step in range(1, len(cu)):
            for j in (i0 - step, i0 + step):
                if not 0 <= j < len(cu) or cu[j].name not in zones:
                    continue
                hit = np.zeros(sel.size, bool)
                for poly in zones[cu[j].name]:
                    hit |= _in_polygon(poly, xs, ys)
                hit &= ~found
                if not hit.any():
                    continue
                a, b = sorted((cu[i0], cu[j]), key=lambda x: x.z_top)
                diel = [x for x in st.layers if x.kind == "dielectric"
                        and x.z_top >= a.z_bot - 1e-9 and x.z_bot <= b.z_top + 1e-9]
                sep = sum(x.t for x in diel) * 1e-3
                s_er = sum(x.t / x.er for x in diel) * 1e-3
                td = sum(x.t * x.tan_d for x in diel) / max(sum(x.t for x in diel), 1e-12)
                k = sel[hit]
                d[k], d_er[k], tand[k], t_ref[k] = sep, s_er, td, cu[j].t * 1e-3
                found |= hit
    return d, d_er, tand, t_ref


@dataclass
class PlaneCavity:
    """A power net's copper as an AC network (module notes), reduced to its pin nodes."""

    net: str
    ref_net: str
    port_names: list[str]  # circuit node of each port (pin nodes, as the DC model names them)
    n: int  # system nodes
    ports: list[int]
    edge_a: np.ndarray
    edge_b: np.ndarray
    edge_g: np.ndarray  # DC conductance of each edge
    sq: np.ndarray  # squares of each plane link (0 for a track)
    t_cu: np.ndarray  # plane copper thickness of each link (m)
    l_link: np.ndarray  # H: mu0 d squares (0 without a reference)
    t_ref: np.ndarray  # reference plane thickness of each link (m; NaN without)
    c_node: np.ndarray  # F per system node
    g_tand: np.ndarray  # tan d per system node (C-weighted)
    keep: np.ndarray
    skin: bool = True
    notes: list[str] = field(default_factory=list)
    l_edge: np.ndarray | None = None  # H of each track or via edge (0: none)
    _cache: dict = field(default_factory=dict, repr=False)

    def _series(self, f):
        """Admittance of every edge at ``f``."""
        if f <= 0:
            return self.edge_g.astype(complex)
        w = 2 * math.pi * f
        plane = self.sq > 0
        z = np.zeros(self.edge_g.size, dtype=complex)
        z[~plane] = 1.0 / self.edge_g[~plane]
        if self.l_edge is not None:
            z[~plane] += 1j * w * self.l_edge[~plane]
        if plane.any():
            sq, t1 = self.sq[plane], self.t_cu[plane]
            if self.skin:
                ref = ~np.isnan(self.t_ref[plane])
                zs = surface_z(f, t1) + np.where(
                    ref, surface_z(f, np.nan_to_num(self.t_ref[plane], nan=1.0)), 0)
                z[plane] = sq * zs
            else:
                z[plane] = 1.0 / self.edge_g[plane]
            z[plane] += 1j * w * self.l_link[plane]
        return 1.0 / z

    def _system(self, f):
        from scipy.sparse import coo_matrix

        y = self._series(f)
        a, b = self.edge_a, self.edge_b
        rows = np.concatenate([a, b, a, b])
        cols = np.concatenate([a, b, b, a])
        vals = np.concatenate([y, y, -y, -y])
        w = 2 * math.pi * f
        diag = w * self.c_node * self.g_tand + 1j * w * self.c_node
        idx = np.arange(self.n)
        rows = np.concatenate([rows, idx])
        cols = np.concatenate([cols, idx])
        vals = np.concatenate([vals, diag])
        return coo_matrix((vals, (rows, cols)), shape=(self.n, self.n)).tocsc()

    def y(self, f: float) -> np.ndarray:
        """Admittance matrix (S) at the ports, each port to the reference."""
        key = float(f)
        got = self._cache.get(key)
        if got is not None:
            return got
        from scipy.sparse.linalg import splu

        A = self._system(key)
        ports = self.ports
        pset = set(ports)
        internal = [i for i in range(self.n) if self.keep[i] and i not in pset]
        App = A[ports][:, ports].toarray()
        if internal:
            Aii = A[internal][:, internal].tocsc()
            Aip = A[internal][:, ports].toarray()
            yr = App - A[ports][:, internal] @ splu(Aii).solve(Aip)
        else:
            yr = App
        if len(self._cache) > 4096:
            self._cache.clear()
        self._cache[key] = yr
        return yr

    def z(self, f: float) -> np.ndarray:
        """Impedance matrix (ohm) between the ports and the reference (f > 0)."""
        return np.linalg.inv(self.y(f))

    def z_port(self, freqs, port: str, other: str | None = None) -> np.ndarray:
        """Z between ``port`` and the reference (or the transfer impedance to ``other``)."""
        i = self.port_names.index(port)
        j = i if other is None else self.port_names.index(other)
        return np.array([self.z(f)[i, j] for f in np.atleast_1d(freqs)])

    def resonances(self, count: int = 6) -> np.ndarray:
        """The lowest ``count`` cavity modes (Hz) of the lossless plane, ports open: the
        generalized eigenvalues of the grid's inverse-inductance and capacitance matrices
        (the zero-frequency mode left out)."""
        from scipy.sparse import coo_matrix, diags
        from scipy.sparse.csgraph import connected_components
        from scipy.sparse.linalg import eigsh

        plane = (self.l_link > 0)
        a, b, k = self.edge_a[plane], self.edge_b[plane], 1.0 / self.l_link[plane]
        nodes = np.unique(np.concatenate([a, b]))
        nodes = nodes[self.c_node[nodes] > 0]
        ix = -np.ones(self.n, int)
        ix[nodes] = np.arange(nodes.size)
        m = (ix[a] >= 0) & (ix[b] >= 0)
        a, b, k = ix[a[m]], ix[b[m]], k[m]
        nn = nodes.size
        K = coo_matrix((np.concatenate([k, k, -k, -k]),
                        (np.concatenate([a, b, a, b]), np.concatenate([a, b, b, a]))),
                       shape=(nn, nn)).tocsc()
        C = diags(self.c_node[nodes]).tocsc()
        n_pieces = connected_components(K != 0, directed=False)[0]
        want = min(count + n_pieces, nn - 2)
        if want < 1:
            return np.zeros(0)
        w2 = eigsh(K, k=want, M=C, sigma=-1e-3 * float(K.diagonal().max() / C.diagonal().max()),
                   which="LM", return_eigenvectors=False)
        w2 = np.sort(w2)[n_pieces:]
        return np.sqrt(np.maximum(w2, 0)) / (2 * math.pi)

    def spice_grid(self, ac_port: str, title: str = "plane cavity") -> str:
        """The lossless-skin grid (DC sheet R, L, C, tan d as G) as an ngspice AC deck with a
        1 A source into ``ac_port`` (for cross-checks)."""
        lines = [f"* {title}"]

        def nm(i):
            return f"n{i}"

        for e, (a, b) in enumerate(zip(self.edge_a, self.edge_b, strict=True)):
            if not (self.keep[a] and self.keep[b]):
                continue
            r = 1.0 / self.edge_g[e]
            ind = self.l_link[e] + (self.l_edge[e] if self.l_edge is not None else 0.0)
            if ind > 0:
                lines += [f"R{e} {nm(a)} m{e} {r:.15g}", f"L{e} m{e} {nm(b)} {ind:.15g}"]
            else:
                lines.append(f"R{e} {nm(a)} {nm(b)} {r:.15g}")
        for i in range(self.n):
            if self.keep[i] and self.c_node[i] > 0:
                lines.append(f"C{i} {nm(i)} 0 {self.c_node[i]:.15g}")
        p = self.ports[self.port_names.index(ac_port)]
        lines.append(f"I1 0 {nm(p)} AC 1")
        return "\n".join(lines)


def extract_cavity(pcb, st, graph, net: str, pins, home, ref_net: str = "GND",
                   h: float = 0.25, skin: bool = True, inductance: bool = True,
                   cache: dict | None = None) -> PlaneCavity:
    """The AC model of a power net (module notes): the DC model of
    :func:`quirket.layout.plane.extract_power` on the same grid, plus L and C (``cache``:
    solved cross-sections, for the tracks' inductance)."""
    from quirket.layout.plane import _assemble

    sy = _assemble(pcb, st, graph, net, pins, home, h, inductance=inductance, cache=cache)
    n = sy.G.shape[0]
    cells = sy.cells
    d, d_er, tand, t_ref = _ref_planes(pcb, st, sy.cell_layer, cells, ref_net)
    has = ~np.isnan(d)
    notes = list(sy.notes)
    if not has.any():
        notes.append(f"no {ref_net} plane under or over any of {net}'s plane cells: no cavity")
    elif not has.all():
        notes.append(f"{int((~has).sum())} of {has.size} plane cells have no {ref_net} plane "
                     "next to them: no capacitance or plane inductance there")
    area = cells[:, 2] * cells[:, 3] * 1e-6 if len(cells) else np.zeros(0)
    c_cell = np.where(has, EPS0 * area / np.where(has, d_er, 1.0), 0.0)
    c_node = np.zeros(n)
    tan_node = np.zeros(n)
    np.add.at(c_node, sy.cell_to, c_cell)
    np.add.at(tan_node, sy.cell_to, c_cell * tand)
    g_tand = np.divide(tan_node, c_node, out=np.zeros(n), where=c_node > 0)
    ec = sy.edge_cell
    plane = ec >= 0
    cu_t = np.array([st.copper(x).t * 1e-3 if st.layers else 35e-6 for x in sy.cell_layer]) \
        if len(cells) else np.zeros(0)
    t_cu = np.where(plane, cu_t[np.maximum(ec, 0)] if len(cells) else 0.0, 0.0)
    g_sheet = np.where(plane, t_cu / RHO_CU, 0.0)
    sq = np.where(plane, g_sheet / sy.edge_g, 0.0)  # squares (the pad-edge links count half)
    d_link = np.where(plane, d[np.maximum(ec, 0)] if len(cells) else np.nan, np.nan)
    l_link = np.where(plane & ~np.isnan(d_link), MU0 * np.nan_to_num(d_link) * sq, 0.0)
    t_ref_link = np.where(plane, t_ref[np.maximum(ec, 0)] if len(cells) else np.nan, np.nan)
    port_names = [sy.port_name[p] for p in sy.ports]
    return PlaneCavity(net, ref_net, port_names, n, list(sy.ports), sy.edge_a, sy.edge_b,
                       sy.edge_g, sq, t_cu, l_link, t_ref_link, c_node, g_tand, sy.keep, skin,
                       notes, l_edge=sy.edge_l)


def conductance_matrix(names: list[str], resistors) -> np.ndarray:
    """Nodal conductance matrix over ``names`` of resistors (a, b, ohm) between them."""
    ix = {n: i for i, n in enumerate(names)}
    g = np.zeros((len(names), len(names)))
    for a, b, r in resistors:
        i, j = ix[a], ix[b]
        g[i, i] += 1 / r
        g[j, j] += 1 / r
        g[i, j] -= 1 / r
        g[j, i] -= 1 / r
    return g


class PlaneElement(E.Element):
    """A plane in a circuit: ports (pin nodes) and the reference node. DC and transient: the
    DC conductances between the pins (``g_dc``: the DC model's when given, else the cavity's
    own grid at DC). AC: those plus the cavity's admittance less its own DC part, so the
    response runs into the DC model's at low frequency."""

    time_varying = False

    def __init__(self, name, cavity: PlaneCavity, ref_node: str = "GND", g_dc=None):
        super().__init__(name, [*cavity.port_names, ref_node])
        self.cav = cavity
        self.g_own = cavity.y(0.0).real  # no capacitance at DC: the Kron-reduced conductances
        self.g_dc = self.g_own if g_dc is None else np.asarray(g_dc, dtype=float)

    def _stamp_matrix(self, m, G):
        k = len(self.cav.port_names)
        ix = self.ix[:k]
        ref = self.ix[k]
        full = np.zeros((k + 1, k + 1), dtype=m.dtype)
        full[:k, :k] = m
        full[:k, k] = -m.sum(axis=1)
        full[k, :k] = -m.sum(axis=0)
        full[k, k] = m.sum()
        nodes = [*ix, ref]
        for i, a in enumerate(nodes):
            for j, b in enumerate(nodes):
                if full[i, j] != 0:
                    G.add(a, b, full[i, j])

    def stamp_static(self, G, C):
        self._stamp_matrix(self.g_dc, G)

    def stamp_ac(self, w, Y):
        f = w / (2 * math.pi)
        self._stamp_matrix(self.cav.y(f) - self.g_own, Y)

    def spice(self, nm):
        """The DC network (what the transient runs) as resistors."""
        import re

        base = re.sub(r"[^A-Za-z0-9_]", "_", self.name)
        out = []
        names = self.cav.port_names
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                g = -self.g_dc[i, j]
                if g > 0:
                    out.append(f"R{base}_{i}_{j} {nm(self.nodes[i])} {nm(self.nodes[j])} {1 / g:.15g}")
        return out


class PlaneNetwork(Block):
    """A power net's plane in a circuit (no pins of its own): DC model ``model``
    (:class:`quirket.layout.plane.PowerModel`) for DC and transient, ``cavity`` in AC."""

    def __init__(self, name: str, model, cavity: PlaneCavity, ref_node: str = "GND"):
        super().__init__(name)
        self.model, self.cavity, self.ref_node = model, cavity, ref_node

    def build(self, b):
        names = self.cavity.port_names
        rs = [r for r in self.model.resistors if r[0] in names and r[1] in names]
        el = PlaneElement(self.name, self.cavity, self.ref_node, conductance_matrix(names, rs))
        el.nodes = [b._n(x) for x in el.nodes]
        b._add(el)
