"""Quasi-static 2D cross-section solver (M5 stage B).

Solves Laplace's equation div(er grad phi) = 0 on a graded rectangular grid by finite volumes,
with the signal conductor at 1 V and reference conductors at 0 V. The capacitance per metre is
taken from the stored energy, C = eps0 * sum(G * dphi^2) over grid edges, once with the real
dielectrics and once in air (C0). Then

    Z0 = 1 / (c0 sqrt(C C0)),   eps_eff = C / C0,   L = 1 / (c0^2 C0)

All lengths are in metres. The box's side walls are magnetic (zero normal field); its top and
bottom are either ground planes or, for open structures, far magnetic walls.

Dielectrics are horizontal slabs, with rectangles of their own drawn over them (a solder mask
that follows the traces); a conductor may be a trapezoid (an etched track: ``inset_top`` /
``inset_bottom`` narrow its top or bottom edge on each side), which the grid steps along.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

EPS0 = 8.8541878128e-12
C0 = 299_792_458.0


@dataclass
class Rect:
    x0: float
    y0: float
    x1: float
    y1: float
    v: float  # 1.0 for the signal, 0.0 for a reference
    group: int | None = None  # signal rectangles with one group are one conductor (matrix solve)
    inset_top: float = 0.0  # the top edge is this much narrower on each side (an etched track)
    inset_bottom: float = 0.0  # likewise the bottom edge

    def inside(self, xs: np.ndarray, ys: np.ndarray, tol: float = 1e-15) -> np.ndarray:
        """Mask [len(ys), len(xs)] of grid nodes in the conductor (its trapezoid)."""
        my = (ys >= self.y0 - tol) & (ys <= self.y1 + tol)
        if not (self.inset_top or self.inset_bottom):
            mx = (xs >= self.x0 - tol) & (xs <= self.x1 + tol)
            return my[:, None] & mx[None, :]
        f = np.clip((ys - self.y0) / ((self.y1 - self.y0) or 1.0), 0.0, 1.0)
        inset = self.inset_bottom + f * (self.inset_top - self.inset_bottom)
        a, b = (self.x0 + inset)[:, None], (self.x1 - inset)[:, None]
        return my[:, None] & (xs[None, :] >= a - tol) & (xs[None, :] <= b + tol)

    def keys(self) -> tuple[list[float], list[float]]:
        """Grid lines it needs: x at its corners, y at its top and bottom."""
        xs = {self.x0, self.x1, self.x0 + self.inset_top, self.x1 - self.inset_top,
              self.x0 + self.inset_bottom, self.x1 - self.inset_bottom}
        return sorted(xs), [self.y0, self.y1]


@dataclass
class Geometry:
    """A box [x0, x1] x [y0, y1] with horizontal dielectric slabs and conductor rectangles."""

    x0: float
    x1: float
    y0: float
    y1: float
    slabs: list[tuple[float, float, float]] = field(default_factory=list)  # (ya, yb, er)
    conductors: list[Rect] = field(default_factory=list)
    ground_bottom: bool = False
    ground_top: bool = False
    # dielectric rectangles (x0, y0, x1, y1, er) over the slabs, later ones on top
    regions: list[tuple[float, float, float, float, float]] = field(default_factory=list)

    def er_at(self, y: float) -> float:
        for ya, yb, er in self.slabs:
            if ya <= y <= yb:
                return er
        return 1.0


@dataclass
class Result:
    c: float  # F/m with dielectrics
    c_air: float  # F/m in air
    nodes: int

    @property
    def z0(self) -> float:
        return 1.0 / (C0 * math.sqrt(self.c * self.c_air))

    @property
    def eps_eff(self) -> float:
        return self.c / self.c_air

    @property
    def l(self) -> float:  # H/m
        return 1.0 / (C0**2 * self.c_air)

    @property
    def delay(self) -> float:  # s/m
        return math.sqrt(self.eps_eff) / C0


def _axis(keys, fine: set[float], hmin: float, hmax: float, ratio: float) -> np.ndarray:
    """Grid lines through every key, spacing hmin at the 'fine' keys growing by ``ratio``."""
    keys = sorted(set(keys))
    pts = [keys[0]]
    for a, b in itertools.pairwise(keys):
        ha = hmin if a in fine else hmax
        hb = hmin if b in fine else hmax
        # march from both ends towards the middle
        left, right, x, y, h1, h2 = [], [], a, b, ha, hb
        while y - x > 1e-15:
            if y - x <= max(h1, h2) * 1.5:
                n = max(1, round((y - x) / max(h1, h2)))
                left += list(np.linspace(x, y, n + 1)[1:-1])
                break
            if h1 <= h2:
                x += h1
                left.append(x)
                h1 = min(h1 * ratio, hmax)
            else:
                y -= h2
                right.append(y)
                h2 = min(h2 * ratio, hmax)
        pts += left + right[::-1] + [b]
    return np.array(sorted(set(np.round(pts, 15))))


def _grid(geo: Geometry, hmin: float, hmax: float, ratio: float):
    """Grid lines: through every conductor corner, slab and region edge; fine (``hmin``) at
    the conductors' edges and the dielectric boundaries, growing by ``ratio`` to ``hmax``."""
    cx, cy = set(), set()
    for c in geo.conductors:
        kx, ky = c.keys()
        cx |= set(kx)
        cy |= set(ky)
    rx = {v for r in geo.regions for v in (r[0], r[2])}
    ry = {v for r in geo.regions for v in (r[1], r[3])}
    sy = {v for sl in geo.slabs for v in sl[:2]}
    xk = [x for x in {geo.x0, geo.x1} | cx | rx if geo.x0 <= x <= geo.x1]
    yk = [y for y in {geo.y0, geo.y1} | cy | ry | sy if geo.y0 <= y <= geo.y1]
    xs = _axis(xk, (cx | rx) - {geo.x0, geo.x1}, hmin, hmax, ratio)
    ys = _axis(yk, cy | ry | sy, hmin, hmax, ratio)
    return xs, ys


def _er_cells(geo: Geometry, xs, ys, dielectric: bool) -> np.ndarray:
    """er of each grid cell [row, column]: the slabs, then the regions over them."""
    ym, xm = 0.5 * (ys[:-1] + ys[1:]), 0.5 * (xs[:-1] + xs[1:])
    if not dielectric:
        return np.ones((len(ym), len(xm)))
    er = np.repeat(np.array([geo.er_at(y) for y in ym])[:, None], len(xm), axis=1)
    for x0, y0, x1, y1, e in geo.regions:
        er[np.ix_((ym > y0) & (ym < y1), (xm > x0) & (xm < x1))] = e
    return er


def _fixed(geo: Geometry, xs, ys, volts) -> np.ndarray:
    fixed = np.full((len(ys), len(xs)), np.nan)
    for c, v in zip(geo.conductors, volts, strict=True):
        fixed[c.inside(xs, ys)] = v
    if geo.ground_bottom:
        fixed[0, :] = 0.0
    if geo.ground_top:
        fixed[-1, :] = 0.0
    return fixed


def _edges(geo: Geometry, xs, ys, dielectric: bool):
    """Grid edges (a, b) and their conductances eps_r * face / length (finite volumes)."""
    nx, ny = len(xs), len(ys)
    hx, hy = np.diff(xs), np.diff(ys)
    er = _er_cells(geo, xs, ys, dielectric)
    idx = np.arange(nx * ny).reshape(ny, nx)
    # x-directed edges between (j, i) and (j, i+1): half of cell rows j-1 and j each
    ex_g = np.zeros((ny, nx - 1))
    ex_g[:-1, :] += er * (hy[:, None] / 2) / hx[None, :]
    ex_g[1:, :] += er * (hy[:, None] / 2) / hx[None, :]
    # y-directed edges between (j, i) and (j+1, i): half of cell columns i-1 and i each
    ey_g = np.zeros((ny - 1, nx))
    ey_g[:, :-1] += er * (hx[None, :] / 2) / hy[:, None]
    ey_g[:, 1:] += er * (hx[None, :] / 2) / hy[:, None]
    ea = np.concatenate([idx[:, :-1].ravel(), idx[:-1, :].ravel()])
    eb = np.concatenate([idx[:, 1:].ravel(), idx[1:, :].ravel()])
    eg = np.concatenate([ex_g.ravel(), ey_g.ravel()])
    return ea, eb, eg


def solve(geo: Geometry, hmin: float, hmax: float, ratio: float = 1.2) -> Result:
    xs, ys = _grid(geo, hmin, hmax, ratio)
    return Result(_cap(geo, xs, ys, True), _cap(geo, xs, ys, False), len(xs) * len(ys))


@dataclass
class MatrixResult:
    """Per-metre matrices of n coupled signal conductors (SI): Maxwell C with and without
    dielectrics; L from the air solution."""

    c: np.ndarray
    c_air: np.ndarray
    nodes: int

    @property
    def l(self) -> np.ndarray:
        return np.linalg.inv(self.c_air) / C0**2

    def modes(self) -> dict:
        """Even and odd mode Z0 and delay of a symmetric pair (signals 0 and 1)."""
        L, C = self.l, self.c
        out = {}
        for name, sgn in (("even", 1.0), ("odd", -1.0)):
            lm, cm = L[0, 0] + sgn * L[0, 1], C[0, 0] + sgn * C[0, 1]
            out[name] = {"z0": math.sqrt(lm / cm), "delay": math.sqrt(lm * cm)}
        return out


def _signals(geo: Geometry) -> list[list[int]]:
    groups: dict = {}
    for i, c in enumerate(geo.conductors):
        if c.v > 0:
            groups.setdefault(c.group if c.group is not None else ("rect", i), []).append(i)
    return list(groups.values())


def solve_matrix(geo: Geometry, hmin: float, hmax: float, ratio: float = 1.2) -> MatrixResult:
    """Like `solve`, for every signal conductor at once (each driven in turn, others at 0 V)."""
    xs, ys = _grid(geo, hmin, hmax, ratio)
    sig = _signals(geo)
    return MatrixResult(_cap_matrix(geo, xs, ys, True, sig), _cap_matrix(geo, xs, ys, False, sig),
                        len(xs) * len(ys))


def _cap_matrix(geo, xs, ys, dielectric, sig) -> np.ndarray:
    n = len(sig)
    phis, (ea, eb, eg) = [], (None, None, None)
    lu = None
    for i in range(n):
        volts = [1.0 if k in sig[i] else 0.0 for k in range(len(geo.conductors))]
        phi, ea, eb, eg, lu = _potential(geo, xs, ys, dielectric, volts, lu)
        phis.append(phi[ea] - phi[eb])
    c = np.array([[EPS0 * float(np.sum(eg * phis[i] * phis[j])) for j in range(n)]
                  for i in range(n)])
    return 0.5 * (c + c.T)


def _potential(geo, xs, ys, dielectric, volts, lu=None):
    """Potential on the grid with conductor k at ``volts[k]``; reuses a factorisation ``lu``."""
    ea, eb, eg = _edges(geo, xs, ys, dielectric)
    n = len(xs) * len(ys)
    k = sp.csr_matrix((np.concatenate([eg, eg, -eg, -eg]),
                       (np.concatenate([ea, eb, ea, eb]), np.concatenate([ea, eb, eb, ea]))),
                      shape=(n, n))
    fv = _fixed(geo, xs, ys, volts).ravel()
    isfix = ~np.isnan(fv)
    free = np.where(~isfix)[0]
    fx = np.where(isfix)[0]
    phi = np.zeros(n)
    phi[fx] = fv[fx]
    if lu is None:
        lu = spla.splu(k[free][:, free].tocsc())
    phi[free] = lu.solve(-(k[free][:, fx] @ phi[fx]))
    return phi, ea, eb, eg, lu


def cohn_coupled_z0(w: float, s: float, b: float, er: float) -> dict:
    """Exact even and odd Z0 of two zero-thickness strips centred between planes (Cohn 1955)."""
    from scipy.special import ellipk

    a, c = math.pi * w / (2 * b), math.pi * (w + s) / (2 * b)
    out = {}
    for name, k in (("even", math.tanh(a) * math.tanh(c)), ("odd", math.tanh(a) / math.tanh(c))):
        out[name] = 30 * math.pi / math.sqrt(er) * ellipk(1 - k * k) / ellipk(k * k)
    return out


def _cap(geo: Geometry, xs, ys, dielectric: bool) -> float:
    phi, ea, eb, eg, _lu = _potential(geo, xs, ys, dielectric, [c.v for c in geo.conductors])
    d = phi[ea] - phi[eb]
    return EPS0 * float(np.sum(eg * d * d))


# ---------------------------------------------------------------------------------------------
def stripline(w: float, b: float, er: float, t: float = 0.0, offset: float = 0.0,
              side: float | None = None, hmin: float | None = None) -> Result:
    """Strip of width w and thickness t between ground planes b apart.

    ``offset`` moves the strip's centre line up from the middle of the gap.
    """
    side = side if side is not None else w / 2 + 6 * b
    yc = b / 2 + offset
    strip = Rect(-w / 2, yc - t / 2, w / 2, yc + t / 2, 1.0)
    geo = Geometry(-side, side, 0.0, b, [(0.0, b, er)], [strip], ground_bottom=True,
                   ground_top=True)
    hmin = hmin if hmin is not None else min(w, b) / 1000
    return solve(geo, hmin, b / 20, 1.15)


def mask_regions(strips: list[Rect], x0: float, x1: float, y_sub: float, up: bool, t: float,
                 mask: float, er_mask: float, fill: float) -> list[tuple]:
    """Solder mask over traces on a substrate surface at ``y_sub`` (traces on the ``up`` side
    of it, ``t`` thick): ``mask`` thick on the substrate and around each trace (a conformal
    coat), and between traces up to ``fill`` of the trace thickness more (0: conformal, 1:
    the gaps filled to the trace tops, then ``mask`` over all)."""
    if mask <= 0:
        return []
    s = 1.0 if up else -1.0
    surf = y_sub + s * (mask + min(max(fill, 0.0), 1.0) * t)
    out = [(x0, min(y_sub, surf), x1, max(y_sub, surf), er_mask)]
    for c in strips:
        far = y_sub + s * (t + mask)
        out.append((c.x0 - mask, min(y_sub, far), c.x1 + mask, max(y_sub, far), er_mask))
    return out


def microstrip(w: float, h: float, er: float, t: float = 0.0, mask: float = 0.0,
               er_mask: float = 1.0, side: float | None = None, top: float | None = None,
               hmin: float | None = None, mask_fill: float = 1.0, etch: float = 0.0) -> Result:
    """Strip of width w and thickness t on a substrate h thick, with an optional solder mask
    ``mask`` thick (:func:`mask_regions`: ``mask_fill`` 1 fills to the strip's top, the
    earlier model; 0 is a conformal coat). ``etch``: the top edge is ``etch * t`` narrower on
    each side (top width ``w - 2 etch t``).
    """
    side = side if side is not None else w / 2 + 15 * h
    top = top if top is not None else 30 * h
    strip = Rect(-w / 2, h, w / 2, h + t, 1.0, inset_top=etch * t)
    regions = mask_regions([strip], -side, side, h, True, t, mask, er_mask, mask_fill)
    geo = Geometry(-side, side, 0.0, top, [(0.0, h, er)], [strip], ground_bottom=True,
                   regions=regions)
    hmin = hmin if hmin is not None else min(w, h) / 1000
    return solve(geo, hmin, h / 4, 1.15)


def cohn_stripline_z0(w: float, b: float, er: float) -> float:
    """Exact Z0 of a zero-thickness strip centred between planes (Cohn 1954)."""
    from scipy.special import ellipk

    k = 1.0 / math.cosh(math.pi * w / (2 * b))
    kp = math.tanh(math.pi * w / (2 * b))
    return 30 * math.pi / math.sqrt(er) * ellipk(k * k) / ellipk(kp * kp)
