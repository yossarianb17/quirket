"""Signal vias as circuit elements (M5 stage D): barrel R and L, pad capacitance.

Closed forms (Johnson and Graham, *High-Speed Digital Design*, Prentice Hall 1993, section 7.3,
converted from inches to mm):

* barrel inductance  L = 0.2 nH/mm * h * (ln(4 h / d) + 1),  h barrel length, d drill;
* pad capacitance    C = 1.41 pF/in * er * T * D1 / (D2 - D1),  T board thickness the via
  crosses, D1 pad diameter, D2 antipad (clearance hole) diameter in the planes (kept for
  reference only: on rev C it is 39 % above openEMS, gate G4c, so the model uses the field
  solve below);
* barrel resistance  R = rho h / (pi (d - t) t),  plating thickness t (default 25 um).

Pad capacitance comes from `via_capacitance_field`: an axisymmetric electrostatic solve of the
via (barrel, a pad on every copper layer) in the board's stackup, with each plane a grounded
sheet that has a round clearance hole. The antipad is measured on the board: on each copper
layer that has fill of another net around the via, twice the distance from the via centre to
the nearest fill edge (8 rays). A via with no plane around it gets no pad capacitance.

Gate G4c compares the capacitance with openEMS (vault/Milestones/M5-layout/Decisions/Layout -
via capacitance.md).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from quirket.layout.stackup import RHO_CU, _ray_to_fill

PLATING = 0.025  # mm, barrel copper (IPC-6012 class 2 averages 20 um at least)


def via_inductance(h: float, d: float) -> float:
    """H, for a barrel h mm long with drill d mm."""
    return 0.2e-9 * h * (math.log(4 * h / d) + 1)


def via_capacitance(t: float, er: float, d_pad: float, d_antipad: float) -> float:
    """F, pad to planes for a via crossing t mm of board."""
    if d_antipad <= d_pad:
        return 0.0
    return 1.41e-12 * er * (t / 25.4) * d_pad / (d_antipad - d_pad)


AIR = 3.0  # mm of air modelled beyond each outer copper layer
R_OUT = 10.0  # times the largest clearance radius: the outer edge of the model


def via_capacitance_field(st, drill: float, pad: float, antipads: dict[str, float],
                          h: float = 0.005, lids: float | None = None,
                          r_wall: float | None = None) -> float:
    """F, via to the planes: axisymmetric finite-volume Laplace solve in (r, z).

    ``antipads`` maps each plane layer (copper with fill of another net around the via) to its
    clearance diameter in mm. The via is the barrel from the top to the bottom copper and a pad
    of diameter ``pad`` on every copper layer. Planes reach the outer edge of the model; the
    outer surfaces are open (no flux). For the openEMS bench, ``lids`` (mm of air to grounded
    lids above and below) and ``r_wall`` (mm, grounded outer wall) close the box instead.
    """
    import scipy.sparse as sp
    import scipy.sparse.linalg as spla

    from quirket.layout.xsection import EPS0, _axis

    cu = [x for x in st.layers if x.kind == "copper"]
    z_top, z_bot = cu[0].z_top, cu[-1].z_bot
    air = lids if lids is not None else AIR
    za, zb = z_top - air, z_bot + air
    r_max = r_wall if r_wall is not None else R_OUT * max([pad, *antipads.values()]) / 2
    rd, rp = drill / 2, pad / 2
    ra = {k: v / 2 for k, v in antipads.items()}
    r_keys = [0.0, rd, rp, r_max, *ra.values()]
    rs = _axis(r_keys, {rd, rp, *ra.values()}, h, max(h * 20, rp), 1.2)
    z_keys = {round(v, 9) for x in st.layers for v in (x.z_top, x.z_bot)} | {za, zb}
    z_keys = sorted(z for z in z_keys if za <= z <= zb)
    zs = _axis(z_keys, set(z_keys), h, max(h * 20, 0.1), 1.2)
    nr, nz = len(rs), len(zs)

    # permittivity of each cell (between grid lines), by the material at its centre
    rc, zc = (rs[:-1] + rs[1:]) / 2, (zs[:-1] + zs[1:]) / 2
    er_z = np.ones(nz - 1)
    for k, z in enumerate(zc):
        lay = next((x for x in st.layers if x.z_top <= z <= x.z_bot), None)
        if lay is None:
            continue
        if lay.kind == "copper":  # resin between the copper features
            i = st.layers.index(lay)
            nb = [x for x in st.layers[max(i - 1, 0):i + 2] if x.kind == "dielectric"]
            er_z[k] = max((x.er for x in nb), default=1.0) if nb else (
                next((x.er for x in st.layers[max(i - 1, 0):i + 2] if x.kind == "mask"), 1.0))
        else:
            er_z[k] = lay.er
    eps = np.tile(er_z, (nr - 1, 1))  # [i_r, j_z]

    # conductors on the vertices: 1 = via, 0 = ground, nan = free
    fix = np.full((nr, nz), np.nan)
    R, Z = np.meshgrid(rs, zs, indexing="ij")
    tol = 1e-9
    for x in cu:
        inz = (Z >= x.z_top - tol) & (Z <= x.z_bot + tol)
        if x.name in ra:
            fix[inz & (R >= ra[x.name] - tol)] = 0.0
        fix[inz & (R <= rp + tol)] = 1.0
    fix[(Z >= z_top - tol) & (Z <= z_bot + tol) & (R <= rd + tol)] = 1.0
    if lids is not None:
        fix[:, 0] = fix[:, -1] = 0.0
    if r_wall is not None:
        fix[-1, :] = 0.0

    # conductances between neighbouring vertices (units of length, mm)
    rh = np.concatenate([[0.0], rc, [rs[-1]]])  # control-volume edges in r
    dz = np.diff(zs)
    dr = np.diff(rs)
    idx = np.arange(nr * nz).reshape(nr, nz)
    rows, cols, vals = [], [], []

    def link(a, b, g):
        rows.extend([a, b])
        cols.extend([b, a])
        vals.extend([g, g])

    for i in range(nr - 1):  # radial links (i, j) - (i + 1, j)
        for j in range(nz):
            e = 0.0
            if j > 0:
                e += eps[i, j - 1] * dz[j - 1] / 2
            if j < nz - 1:
                e += eps[i, j] * dz[j] / 2
            link(idx[i, j], idx[i + 1, j], 2 * np.pi * rc[i] * e / dr[i])
    for j in range(nz - 1):  # axial links (i, j) - (i, j + 1)
        for i in range(nr):
            a = 0.0
            if i > 0:
                a += eps[i - 1, j] * np.pi * (rs[i] ** 2 - rh[i] ** 2)
            if i < nr - 1:
                a += eps[i, j] * np.pi * (rh[i + 1] ** 2 - rs[i] ** 2)
            link(idx[i, j], idx[i, j + 1], a / dz[j])
    n = nr * nz
    G = sp.csr_matrix((vals, (rows, cols)), shape=(n, n))
    deg = np.asarray(G.sum(axis=1)).ravel()
    fixed = ~np.isnan(fix.ravel())
    free = ~fixed
    v_fix = np.nan_to_num(fix.ravel())
    K = (sp.diags(deg) - G).tocsr()
    phi = v_fix.copy()
    rhs = -K[free][:, fixed] @ v_fix[fixed]
    phi[free] = spla.spsolve(K[free][:, free].tocsc(), rhs)
    via = fix.ravel() == 1.0
    q = (K[via] @ phi).sum()  # flux out of the via, per volt
    return float(q * 1e-3 * EPS0)


def via_resistance(h: float, d: float, plating: float = PLATING) -> float:
    """Ohm, plated barrel h mm long with drill d mm."""
    return RHO_CU * h * 1e-3 / (math.pi * (d - plating) * plating * 1e-6)


@dataclass
class ViaInfo:
    x: float
    y: float
    drill: float
    size: float
    antipad: float | None  # mm diameter (mean over the planes), None if no plane around it
    er: float
    antipads: dict | None = None  # plane layer -> clearance diameter, mm


class ViaModel:
    """Per-via numbers for one net (index as in `build_graph`: the net's vias in file order)."""

    def __init__(self, pcb, st, net: str):
        self.pcb, self.st, self.net = pcb, st, net
        self.vias = [v for v in pcb.vias if v.net == net]
        self.copper = [x for x in st.layers if x.kind == "copper"]
        self._info: dict[int, ViaInfo] = {}
        self._st_key = repr([(x.name, x.kind, x.t, x.er) for x in st.layers])

    def info(self, i: int) -> ViaInfo:
        if i not in self._info:
            v = self.vias[i]
            ds = {}
            for cu in self.copper:
                rays = [_ray_to_fill(self.pcb, cu.name, self.net, v.x, v.y,
                                     math.cos(a), math.sin(a), v.size / 2)
                        for a in (k * math.pi / 4 for k in range(8))]
                rays = [r for r in rays if r is not None and r < 2.0]
                if len(rays) >= 6:  # surrounded by fill: a plane with a clearance hole
                    ds[cu.name] = 2 * min(rays)
            diel = [x for x in self.st.layers if x.kind == "dielectric"]
            er = (sum(x.er * x.t for x in diel) / sum(x.t for x in diel)) if diel else 4.5
            self._info[i] = ViaInfo(v.x, v.y, v.drill, v.size,
                                    sum(ds.values()) / len(ds) if ds else None, er, ds)
        return self._info[i]

    def barrel(self, i: int, layer_a: str, layer_b: str) -> tuple[float, float, float]:
        """(length mm, R ohm, L H) of the barrel between two copper layers."""
        a, b = self.st.copper(layer_a), self.st.copper(layer_b)
        h = abs((a.z_top + a.z_bot) / 2 - (b.z_top + b.z_bot) / 2)
        d = self.vias[i].drill
        return h, via_resistance(h, d), via_inductance(h, d)

    def pad_capacitance(self, i: int, layers: list[str] | None = None) -> float:
        """F, the whole via (barrel and every pad, stub included) to the planes around it.

        ``layers`` (the copper layers the net uses) is accepted for the caller's convenience;
        the barrel is there over the full board whichever layers carry the signal."""
        inf = self.info(i)
        if not inf.antipads:
            return 0.0
        key = (self._st_key, round(inf.drill, 4), round(inf.size, 4),
               tuple(sorted((k, round(v, 3)) for k, v in inf.antipads.items())))
        if key not in _FIELD_CACHE:
            ap = {k: round(v, 3) for k, v in inf.antipads.items()}
            _FIELD_CACHE[key] = via_capacitance_field(self.st, inf.drill, inf.size, ap)
        return _FIELD_CACHE[key]


_FIELD_CACHE: dict = {}
