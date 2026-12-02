"""Quasi-static 2D cross-section solver (M5 stage B).

Solves Laplace's equation div(er grad phi) = 0 on a graded rectangular grid by finite volumes,
with the signal conductor at 1 V and reference conductors at 0 V. The capacitance per metre is
taken from the stored energy, C = eps0 * sum(G * dphi^2) over grid edges, once with the real
dielectrics and once in air (C0). Then

    Z0 = 1 / (c0 sqrt(C C0)),   eps_eff = C / C0,   L = 1 / (c0^2 C0)

All lengths are in metres. The box's side walls are magnetic (zero normal field); its top and
bottom are either ground planes or, for open structures, far magnetic walls.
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


def solve(geo: Geometry, hmin: float, hmax: float, ratio: float = 1.2) -> Result:
    xk = [geo.x0, geo.x1] + [c.x0 for c in geo.conductors] + [c.x1 for c in geo.conductors]
    yk = [geo.y0, geo.y1] + [c.y0 for c in geo.conductors] + [c.y1 for c in geo.conductors]
    yk += [s[0] for s in geo.slabs] + [s[1] for s in geo.slabs]
    xk = [x for x in xk if geo.x0 <= x <= geo.x1]
    yk = [y for y in yk if geo.y0 <= y <= geo.y1]
    # fine grid at every conductor edge inside the box (the signal and fill edges facing it)
    inner = [c for c in geo.conductors]
    xf = ({c.x0 for c in inner} | {c.x1 for c in inner}) - {geo.x0, geo.x1}
    yf = {c.y0 for c in inner} | {c.y1 for c in inner}
    xs = _axis(xk, xf, hmin, hmax, ratio)
    ys = _axis(yk, yf | {s[0] for s in geo.slabs} | {s[1] for s in geo.slabs}, hmin, hmax,
               ratio)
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
    xk = [geo.x0, geo.x1] + [c.x0 for c in geo.conductors] + [c.x1 for c in geo.conductors]
    yk = [geo.y0, geo.y1] + [c.y0 for c in geo.conductors] + [c.y1 for c in geo.conductors]
    yk += [s[0] for s in geo.slabs] + [s[1] for s in geo.slabs]
    xk = [x for x in xk if geo.x0 <= x <= geo.x1]
    yk = [y for y in yk if geo.y0 <= y <= geo.y1]
    xf = ({c.x0 for c in geo.conductors} | {c.x1 for c in geo.conductors}) - {geo.x0, geo.x1}
    yf = {c.y0 for c in geo.conductors} | {c.y1 for c in geo.conductors}
    xs = _axis(xk, xf, hmin, hmax, ratio)
    ys = _axis(yk, yf | {s[0] for s in geo.slabs} | {s[1] for s in geo.slabs}, hmin, hmax,
               ratio)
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
    nx, ny = len(xs), len(ys)
    hx, hy = np.diff(xs), np.diff(ys)
    ym = 0.5 * (ys[:-1] + ys[1:])
    er_row = np.array([geo.er_at(y) if dielectric else 1.0 for y in ym])
    idx = np.arange(nx * ny).reshape(ny, nx)
    fixed = np.full((ny, nx), np.nan)
    tol = 1e-15
    for c, v in zip(geo.conductors, volts, strict=True):
        mx = (xs >= c.x0 - tol) & (xs <= c.x1 + tol)
        my = (ys >= c.y0 - tol) & (ys <= c.y1 + tol)
        fixed[np.ix_(my, mx)] = v
    if geo.ground_bottom:
        fixed[0, :] = 0.0
    if geo.ground_top:
        fixed[-1, :] = 0.0
    ex_g = np.zeros((ny, nx - 1))
    ex_g[:-1, :] += (er_row[:, None] * hy[:, None] / 2) / hx[None, :]
    ex_g[1:, :] += (er_row[:, None] * hy[:, None] / 2) / hx[None, :]
    ey_g = np.zeros((ny - 1, nx))
    ey_g[:, :-1] += er_row[:, None] * (hx[None, :] / 2) / hy[:, None]
    ey_g[:, 1:] += er_row[:, None] * (hx[None, :] / 2) / hy[:, None]
    ea = np.concatenate([idx[:, :-1].ravel(), idx[:-1, :].ravel()])
    eb = np.concatenate([idx[:, 1:].ravel(), idx[1:, :].ravel()])
    eg = np.concatenate([ex_g.ravel(), ey_g.ravel()])
    n = nx * ny
    k = sp.csr_matrix((np.concatenate([eg, eg, -eg, -eg]),
                       (np.concatenate([ea, eb, ea, eb]), np.concatenate([ea, eb, eb, ea]))),
                      shape=(n, n))
    fv = fixed.ravel()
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
    nx, ny = len(xs), len(ys)
    hx, hy = np.diff(xs), np.diff(ys)
    ym = 0.5 * (ys[:-1] + ys[1:])
    er_row = np.array([geo.er_at(y) if dielectric else 1.0 for y in ym])  # per cell row
    idx = np.arange(nx * ny).reshape(ny, nx)

    fixed = np.full((ny, nx), np.nan)
    tol = 1e-15
    for c in geo.conductors:
        mx = (xs >= c.x0 - tol) & (xs <= c.x1 + tol)
        my = (ys >= c.y0 - tol) & (ys <= c.y1 + tol)
        fixed[np.ix_(my, mx)] = c.v
    if geo.ground_bottom:
        fixed[0, :] = 0.0
    if geo.ground_top:
        fixed[-1, :] = 0.0

    rows, cols, vals = [], [], []
    # x-directed edges: between (j, i) and (j, i+1); face height from cell rows j-1 and j
    ex_g = np.zeros((ny, nx - 1))
    ex_g[:-1, :] += (er_row[:, None] * hy[:, None] / 2) / hx[None, :]
    ex_g[1:, :] += (er_row[:, None] * hy[:, None] / 2) / hx[None, :]
    # y-directed edges: between (j, i) and (j+1, i); face width from cell columns i-1 and i
    ey_g = np.zeros((ny - 1, nx))
    ey_g[:, :-1] += er_row[:, None] * (hx[None, :] / 2) / hy[:, None]
    ey_g[:, 1:] += er_row[:, None] * (hx[None, :] / 2) / hy[:, None]

    a = idx[:, :-1].ravel()
    b = idx[:, 1:].ravel()
    g = ex_g.ravel()
    a2 = idx[:-1, :].ravel()
    b2 = idx[1:, :].ravel()
    g2 = ey_g.ravel()
    ea = np.concatenate([a, a2])
    eb = np.concatenate([b, b2])
    eg = np.concatenate([g, g2])

    n = nx * ny
    rows = np.concatenate([ea, eb, ea, eb])
    cols = np.concatenate([ea, eb, eb, ea])
    vals = np.concatenate([eg, eg, -eg, -eg])
    k = sp.csr_matrix((vals, (rows, cols)), shape=(n, n))

    fv = fixed.ravel()
    isfix = ~np.isnan(fv)
    free = np.where(~isfix)[0]
    fx = np.where(isfix)[0]
    phi = np.zeros(n)
    phi[fx] = fv[fx]
    rhs = -k[free][:, fx] @ phi[fx]
    phi[free] = spla.spsolve(k[free][:, free].tocsc(), rhs)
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


def microstrip(w: float, h: float, er: float, t: float = 0.0, mask: float = 0.0,
               er_mask: float = 1.0, side: float | None = None, top: float | None = None,
               hmin: float | None = None) -> Result:
    """Strip of width w and thickness t on a substrate h thick, optional conformal-free mask
    layer of thickness ``mask`` covering the whole top surface (above the substrate).
    """
    side = side if side is not None else w / 2 + 15 * h
    top = top if top is not None else 30 * h
    strip = Rect(-w / 2, h, w / 2, h + t, 1.0)
    slabs = [(0.0, h, er)]
    if mask > 0:
        slabs.append((h, h + mask + t, er_mask))
    geo = Geometry(-side, side, 0.0, top, slabs, [strip], ground_bottom=True)
    hmin = hmin if hmin is not None else min(w, h) / 1000
    return solve(geo, hmin, h / 4, 1.15)


def cohn_stripline_z0(w: float, b: float, er: float) -> float:
    """Exact Z0 of a zero-thickness strip centred between planes (Cohn 1954)."""
    from scipy.special import ellipk

    k = 1.0 / math.cosh(math.pi * w / (2 * b))
    kp = math.tanh(math.pi * w / (2 * b))
    return 30 * math.pi / math.sqrt(er) * ellipk(k * k) / ellipk(kp * kp)
