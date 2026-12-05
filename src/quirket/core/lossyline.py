"""Lossy, frequency-dependent transmission lines in the transient: any line model with
``zc(f)``, ``gamma(f)`` and ``r_dc()`` (``quirket.rf.lines`` RLGC and microstrip, board copper's
``SolvedLine``) becomes a passive network the transient engine can run.

Per metre, the line's series impedance ``Z = gamma zc`` and shunt admittance ``Y = gamma / zc``
are fitted over ``f_min .. f_max`` (non-negative least squares, fixed log-spaced corners) as::

    Z(jw) = R0 + jw Linf + sum_k Rk (jw/wk) / (1 + jw/wk)     (Rk parallel Lk = Rk/wk)
    Y(jw) = G0 + jw Cinf + sum_k Gk (jw/wk) / (1 + jw/wk)     (Gk series Ck = Gk/wk)

``R0`` is the model's DC resistance, so the DC operating point is exact. Every term is a
positive R, L, G or C, so the network is passive whatever the fit. The lossless part
(``Linf``, ``Cinf``) is carried by ideal delay lines (exact delay, no lumped-ladder
dispersion); the rest is lumped between them: ``n`` cells of ``line - Z - Y`` (``Y/2`` at
both ports), each cell's delay at most ``CELL_DELAY / f_max``. Skin effect (resistance rising as sqrt(f), internal
inductance falling) and dielectric loss (rising with f) both come out of the sums.

:class:`~quirket.core.elements.ACLine` (lossy lines and board copper) uses this form in a
transient; AC and S-parameter analyses keep the exact closed form.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

F_MAX = 20e9  # default upper fit frequency: edges down to about 20 ps
CELL_DELAY = 1.0  # cell delay at most this many periods of f_max (validated: see tests)


@dataclass
class Fit:
    """Per-metre fitted constants (see the module notes) and the fit's worst relative error
    in Z and Y over the band."""

    r0: float
    l_inf: float
    r_k: np.ndarray
    g0: float
    c_inf: float
    g_k: np.ndarray
    w_k: np.ndarray
    err_z: float
    err_y: float

    def z(self, f):
        w = 2 * np.pi * np.asarray(f, dtype=float)
        x = 1j * w[:, None] / self.w_k
        return self.r0 + 1j * w * self.l_inf + (self.r_k * x / (1 + x)).sum(axis=1)

    def y(self, f):
        w = 2 * np.pi * np.asarray(f, dtype=float)
        x = 1j * w[:, None] / self.w_k
        return self.g0 + 1j * w * self.c_inf + (self.g_k * x / (1 + x)).sum(axis=1)

    @property
    def z0(self) -> float:
        return math.sqrt(self.l_inf / self.c_inf)

    @property
    def delay(self) -> float:
        """Lossless delay per metre (s/m)."""
        return math.sqrt(self.l_inf * self.c_inf)


def fit(model, f_max: float = F_MAX, f_min: float | None = None, per_decade: int = 2) -> Fit:
    """Fit a line model's per-metre Z and Y (module notes) over ``f_min .. f_max``."""
    from scipy.optimize import nnls

    f_min = f_min or min(1e6, f_max / 1e4)
    f = np.logspace(math.log10(f_min), math.log10(f_max), 24 * int(math.log10(f_max / f_min)) + 1)
    w = 2 * np.pi * f
    gm = np.asarray(model.gamma(f), dtype=complex)
    zc = np.asarray(model.zc(f), dtype=complex)
    z, y = gm * zc, gm / zc
    n_dec = math.log10(f_max * 3 / (f_min / 3))
    w_k = 2 * np.pi * np.logspace(math.log10(f_min / 3), math.log10(f_max * 3),
                                  int(per_decade * n_dec) + 1)
    x = (w[:, None] / w_k) ** 2
    re_k = x / (1 + x)  # real part of (jw/wk)/(1+jw/wk)
    im_k = (1 / w_k) / (1 + x)  # imaginary part over w
    r0 = float(model.r_dc())

    def solve(target, const_re):
        """Fit the real part (relative to its own size; the loss is a small part of |Z|) with
        non-negative terms, then set the lossless term so the imaginary part matches at
        ``f_max``. The low-frequency imaginary part then follows from the loss (internal
        inductance of the skin effect, dispersion of a lossy dielectric), as causality needs:
        a model with a loss that grows with frequency and a constant L or C is not causal.
        Returns [const, inf, k...]."""
        re, im = target.real, target.imag / w
        s_re = 1.0 / np.maximum(np.abs(re), 1e-3 * np.abs(target))
        cols = [re_k] if const_re is not None else [np.ones_like(w)[:, None], re_k]
        a = np.column_stack(cols) * s_re[:, None]
        sol, _ = nnls(a, (re - (const_re or 0.0)) * s_re, maxiter=5000)
        const = const_re if const_re is not None else sol[0]
        k = sol if const_re is not None else sol[1:]
        inf = max(float(im[-1] - (k * im_k[-1]).sum()), 0.0)
        return np.concatenate([[const, inf], k])

    sz = solve(z, r0)
    sy = solve(y, None)
    out = Fit(r0, sz[1], sz[2:], sy[0], sy[1], sy[2:], w_k, 0.0, 0.0)
    out.err_z = float(np.max(np.abs(out.z(f) / z - 1)))
    out.err_y = float(np.max(np.abs(out.y(f) / y - 1)))
    return out


_FITS: dict[tuple[int, float], tuple[object, Fit]] = {}


def cached_fit(model, f_max: float = F_MAX) -> Fit:
    """:func:`fit`, once per model object and band (board copper shares one model per layer
    and width between many segments)."""
    key = (id(model), float(f_max))
    got = _FITS.get(key)
    if got is None or got[0] is not model:
        got = _FITS[key] = (model, fit(model, f_max))
    return got[1]


def cells_for(fit_: Fit, length: float, f_max: float = F_MAX) -> int:
    """Cells so that each one's delay is at most ``CELL_DELAY / f_max`` (at least 2)."""
    return max(2, math.ceil(fit_.delay * length * f_max / CELL_DELAY))


def elements(name, p1, n1, p2, n2, model, length, f_max: float = F_MAX, n: int | None = None,
             fit_: Fit | None = None, propagate: bool = False):
    """The transient network of a lossy line between ports (p1, n1) and (p2, n2): a list of
    elements whose internal nodes are named ``{name}~...``. Shunt branches return to ``n1``
    (the reference conductor's loss is not modelled). ``propagate``: the delay lines land a
    step where an edge arrives (:attr:`quirket.core.elements.TLine.propagate`)."""
    from quirket.core import elements as E

    ft = fit_ or fit(model, f_max)
    n = n or cells_for(ft, length, f_max)
    d = length / n
    els = []
    k_node = [0]

    def node():
        k_node[0] += 1
        return f"{name}~{k_node[0]}"

    def series(a, b, frac):
        """Z d frac from a to b."""
        terms = [(r * d * frac, r / wk * d * frac) for r, wk in zip(ft.r_k, ft.w_k, strict=True)
                 if r * d * frac > 1e-9]
        r0 = ft.r0 * d * frac
        hops = len(terms) + (1 if r0 > 0 else 0)
        if hops == 0:
            els.append(E.Resistor(f"{name}~R{len(els)}", a, b, 1e-6))
            return
        x = a
        for i, (r, ind) in enumerate(terms):
            y = b if (i == hops - 1) else node()
            els.append(E.Resistor(f"{name}~R{len(els)}", x, y, r))
            els.append(E.Inductor(f"{name}~L{len(els)}", x, y, ind))
            x = y
        if r0 > 0:
            els.append(E.Resistor(f"{name}~R{len(els)}", x, b, r0))

    def shunt(a, frac):
        if ft.g0 > 0:
            els.append(E.Resistor(f"{name}~G{len(els)}", a, n1, 1.0 / (ft.g0 * d * frac)))
        for g, wk in zip(ft.g_k, ft.w_k, strict=True):
            if g * d * frac < 1e-15:
                continue
            m = node()
            els.append(E.Resistor(f"{name}~G{len(els)}", a, m, 1.0 / (g * d * frac)))
            els.append(E.Capacitor(f"{name}~C{len(els)}", m, n1, g / wk * d * frac))

    td = ft.delay * d
    x = p1
    shunt(p1, 0.5)
    for i in range(n):
        a = node()
        last = i == n - 1
        tl = E.TLine(f"{name}~T{i}", x, n1, a, n2 if last else n1, ft.z0, td)
        tl.quadratic = True
        if propagate:  # land steps where edges arrive at the far port (whole-line delay)
            tl.propagate = (ft.delay * length if i == 0 else None,
                            ft.delay * length if last else None)
        els.append(tl)
        y = p2 if last else node()
        series(a, y, 1.0)
        shunt(y, 0.5 if last else 1.0)
        x = y
    return els
