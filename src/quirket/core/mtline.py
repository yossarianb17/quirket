"""Coupled (multiconductor) transmission lines: n signal conductors over a reference, given per
metre by inductance and capacitance matrices ``l`` and ``c`` (Maxwell form: ``c[i, j] < 0`` off
the diagonal), and optional loss: series resistance ``r`` and skin-effect coefficient
``r_skin`` (ohm/m and ohm/m/sqrt(Hz): a number for every conductor, a list, or a matrix),
shunt conductance ``g`` (S/m, matrix or number) and a loss tangent ``tan_d``.

AC and S-parameters use the exact solution at every frequency: with ``Z = r + r_skin sqrt(f)
(1 + j) + jw l`` and ``Y = g + w c tan_d + jw c``, ``Gamma = sqrtm(Z Y)``, ``Zc = Gamma^-1 Z`` and
``P = expm(-Gamma length)``; each end's rows are the characteristic relations
``V_A - Zc i_A = P (V_B + Zc i_B)`` (and the same from B), finite at every frequency.

A transient runs the modal form. ``W`` from the generalized eigenproblem ``l w = lambda c^-1 w``
(``W^T c^-1 W`` and ``W^T l W`` both diagonal) makes the modes: conductor voltages are
``V = W^-T V_m`` and mode currents ``I_m = W^-1 I``. Each mode is a line of its own: lossless,
the exact delay line (delay ``length sqrt(lambda)``); with loss, the
fitted passive network of :mod:`quirket.core.lossyline` with the modal ``W^T r W``,
``W^-1 g W^-T`` and skin terms. Ideal transformers (one per mode at each end, a winding in
series with every conductor it reaches) join the modes to the conductors. Modal loss keeps the
diagonal of the modal matrices: exact for symmetric lines (a differential pair, equal
conductors) and for equal loss on every conductor in a homogeneous dielectric. Otherwise the
rest of the DC resistance is lumped at the ends (half at each, as a resistance matrix), so DC
stays exact, and ``modal_loss_coupling`` says how large the part lumped or left out (skin and
shunt terms) is.
Decision: vault/Milestones/M8-mixed-signal/Decisions/SI - coupled lines.md.
"""

from __future__ import annotations

import math

import numpy as np

from quirket.core import elements as E


def _matrix(x, n, name, diag_only_ok=True):
    if x is None:
        return np.zeros((n, n))
    a = np.asarray(x, dtype=float)
    if a.ndim == 0:
        return float(a) * np.eye(n)
    if a.ndim == 1 and diag_only_ok:
        if a.size != n:
            raise ValueError(f"{name}: give {n} values, one per conductor")
        return np.diag(a)
    if a.shape != (n, n):
        raise ValueError(f"{name}: give an {n} x {n} matrix")
    if not np.allclose(a, a.T, rtol=1e-9, atol=0):
        raise ValueError(f"{name}: the matrix must be symmetric")
    return a


class MTLParams:
    """Per-metre matrices of an n-conductor line (module notes), checked."""

    def __init__(self, l, c, r=None, r_skin=None, g=None, tan_d=0.0):
        self.l = np.atleast_2d(np.asarray(l, dtype=float))
        n = self.l.shape[0]
        self.n = n
        self.l = _matrix(self.l, n, "l", False)
        self.c = _matrix(c, n, "c", False)
        self.r = _matrix(r, n, "r")
        self.r_skin = _matrix(r_skin, n, "r_skin")
        self.g = _matrix(g, n, "g")
        self.tan_d = float(tan_d)
        for nm, m in (("l", self.l), ("c", self.c)):
            if np.any(np.linalg.eigvalsh(m) <= 0):
                raise ValueError(f"{nm}: the matrix must be positive definite")

    @classmethod
    def pair(cls, z_odd, z_even, eps_odd, eps_even=None, **loss):
        """A symmetric pair from its odd- and even-mode impedances (ohm, each conductor to
        the reference) and effective permittivities."""
        c0 = 299_792_458.0
        eps_even = eps_odd if eps_even is None else eps_even
        vo, ve = c0 / math.sqrt(eps_odd), c0 / math.sqrt(eps_even)
        l11, l12 = (z_even / ve + z_odd / vo) / 2, (z_even / ve - z_odd / vo) / 2
        c11 = (1 / (z_even * ve) + 1 / (z_odd * vo)) / 2
        c12 = (1 / (z_even * ve) - 1 / (z_odd * vo)) / 2
        return cls([[l11, l12], [l12, l11]], [[c11, c12], [c12, c11]], **loss)

    @property
    def lossless(self) -> bool:
        return not (self.r.any() or self.r_skin.any() or self.g.any() or self.tan_d)

    def zy(self, f: float):
        w = 2 * math.pi * f
        z = self.r + self.r_skin * math.sqrt(f) * (1 + 1j) + 1j * w * self.l
        y = self.g + w * self.c * self.tan_d + 1j * w * self.c
        return z, y

    def modes(self):
        """(W, l_m, c_m): conductor voltages V = W^-T V_m and mode currents I_m = W^-1 I; mode
        k is a line with l_m[k] and c_m[k] per metre. W solves ``l w = lambda c^-1 w``, its
        columns scaled so every mode's impedance is the conductors' mean sqrt(l_kk / c_kk)
        (any scale is exact; this one keeps the numbers near the physical ones)."""
        from scipy.linalg import eigh

        lam, w = eigh(self.l, np.linalg.inv(self.c))  # W^T c^-1 W = 1, W^T l W = lam
        z_ref = float(np.mean(np.sqrt(np.diag(self.l) / np.diag(self.c))))
        s = np.sqrt(z_ref / np.sqrt(lam))
        return w * s, lam * s**2, 1.0 / s**2

    def zc(self) -> np.ndarray:
        """Characteristic impedance matrix of the lossless line (V = Zc I for a wave one way)."""
        w, lm, cm = self.modes()
        tv = np.linalg.inv(w).T
        return tv @ np.diag(np.sqrt(lm / cm)) @ tv.T

    def modal_loss(self, w):
        """Modal r, r_skin, g matrices (full; the transient keeps their diagonals)."""
        wi = np.linalg.inv(w)
        return w.T @ self.r @ w, w.T @ self.r_skin @ w, wi @ self.g @ wi.T

    @property
    def modal_loss_coupling(self) -> float:
        """Largest off-diagonal over diagonal entry of the modal loss matrices (0: the modal
        transient is exact in its loss)."""
        w = self.modes()[0]
        worst = 0.0
        for m in self.modal_loss(w):
            d = np.sqrt(np.abs(np.outer(np.diag(m), np.diag(m))))
            off = np.abs(m - np.diag(np.diag(m)))
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(d > 0, off / d, np.where(off > 0, np.inf, 0.0))
            worst = max(worst, float(np.max(ratio)))
        return worst


class ModeLine:
    """One mode as a line model for :mod:`quirket.core.lossyline` (per metre): skin effect
    with its internal inductance, ``r_skin sqrt(f) (1 + j)``, as the exact form uses."""

    def __init__(self, r, l, g, c, r_skin, tan_d):
        self.r, self.l, self.g, self.c, self.r_skin, self.tan_d = r, l, g, c, r_skin, tan_d

    def series(self, f):
        f = np.asarray(f, dtype=float)
        return self.r + self.r_skin * np.sqrt(f) * (1 + 1j) + 2j * np.pi * f * self.l

    def shunt(self, f):
        w = 2 * np.pi * np.asarray(f, dtype=float)
        return self.g + w * self.c * self.tan_d + 1j * w * self.c

    def zc(self, f):
        return np.sqrt(self.series(f) / self.shunt(f))

    def gamma(self, f):
        gm = np.sqrt(self.series(f) * self.shunt(f))
        return np.where(gm.real < 0, -gm, gm)

    def r_dc(self) -> float:
        return self.r


class RMatrix(E.Element):
    """Series resistance matrix between ``ins[k]`` and ``outs[k]``:
    ``v_in - v_out = R i`` (i into ``ins``). SPICE: a 0 V sensing source and current-controlled
    voltage sources per conductor."""

    def __init__(self, name, ins, outs, r):
        super().__init__(name, [*ins, *outs])
        self.r = np.asarray(r, dtype=float)
        self.nc = len(ins)
        self.n_branch = self.nc

    def stamp_static(self, G, C):
        n = self.nc
        for k in range(n):
            a, b, br = self.ix[k], self.ix[n + k], self.br[k]
            G.add(a, br, 1.0)
            G.add(b, br, -1.0)
            G.add(br, a, 1.0)
            G.add(br, b, -1.0)
            for j in range(n):
                if self.r[k, j]:
                    G.add(br, self.br[j], -self.r[k, j])

    def spice(self, nm):
        import re

        base = re.sub(r"[^A-Za-z0-9_]", "_", self.name)
        n, out = self.nc, []
        for k in range(n):
            a, b = nm(self.nodes[k]), nm(self.nodes[n + k])
            terms = [j for j in range(n) if self.r[k, j]]
            nodes = [f"{base}_s{k}"] + [f"{base}_h{k}_{j}" for j in terms[:-1]] + [b]
            out.append(f"V{base}_{k} {a} {nodes[0]} 0")
            if not terms:
                out.append(f"V{base}_z{k} {nodes[0]} {b} 0")
            for i, j in enumerate(terms):
                out.append(f"H{base}_{k}_{j} {nodes[i]} {nodes[i + 1]} V{base}_{j} "
                           f"{self.r[k, j]:.15g}")
        return out


class MTLine(E.Element):
    """n coupled conductors from end A to end B. Nodes: A conductors, A reference, B
    conductors, B reference. Branch currents flow into the line at every conductor node (and
    out at the reference of the same end)."""

    has_history = True
    time_varying = True
    ac_only = True  # a transient runs transient_form()

    def __init__(self, name, a_nodes, ref_a, b_nodes, ref_b, params: MTLParams, length):
        n = params.n
        if len(a_nodes) != n or len(b_nodes) != n:
            raise ValueError(f"{name}: {n} conductors need {n} nodes at each end")
        super().__init__(name, [*a_nodes, ref_a, *b_nodes, ref_b])
        self.p, self.length, self.nc = params, float(length), n
        self.n_branch = 2 * n
        self.dc = False

    def _ix(self):
        n = self.nc
        return self.ix[:n], self.ix[n], self.ix[n + 1:2 * n + 1], self.ix[2 * n + 1]

    def stamp_static(self, G, C):
        a, ra, b, rb = self._ix()
        n = self.nc
        for k in range(n):
            for node, ref, br in ((a[k], ra, self.br[k]), (b[k], rb, self.br[n + k])):
                G.add(node, br, 1.0)
                G.add(ref, br, -1.0)

    def _v_row(self, row, coef, end, Y):
        """Add sum_k coef[k] (v_k - v_ref) at ``end`` ("a" or "b") to ``row``."""
        a, ra, b, rb = self._ix()
        nodes, ref = (a, ra) if end == "a" else (b, rb)
        for k, x in enumerate(coef):
            if x != 0:
                Y.add(row, nodes[k], x)
                Y.add(row, ref, -x)

    def _i_row(self, row, coef, end, Y):
        off = 0 if end == "a" else self.nc
        for k, x in enumerate(coef):
            if x != 0:
                Y.add(row, self.br[off + k], x)

    def stamp_tv(self, t, G):
        if not self.dc:
            return
        n = self.nc
        rdc = np.diag(self.p.r) * self.length
        for k in range(n):
            e = np.zeros(n)
            e[k] = 1.0
            # v_A,k - v_B,k - R i_A,k = 0 ; i_A,k + i_B,k = 0 (no shunt path at DC)
            self._v_row(self.br[k], e, "a", G)
            self._v_row(self.br[k], -e, "b", G)
            G.add(self.br[k], self.br[k], -rdc[k])
            G.add(self.br[n + k], self.br[k], 1.0)
            G.add(self.br[n + k], self.br[n + k], 1.0)

    def exact(self, f: float):
        """(Zc, P) of the exact line at ``f`` Hz (module notes)."""
        from scipy.linalg import expm, sqrtm

        f = max(float(f), 1e-3)
        z, y = self.p.zy(f)
        gam = sqrtm(z @ y)  # principal root: every mode decays (or keeps its level) along z
        zc = np.linalg.solve(gam, z)
        return zc, expm(-gam * self.length)

    def stamp_ac(self, w, Y):
        n = self.nc
        zc, pm = self.exact(w / (2 * math.pi))
        eye = np.eye(n)
        for end, other, off in (("a", "b", 0), ("b", "a", n)):
            for m in range(n):
                row = self.br[off + m]
                # V_end - Zc i_end - P V_other - P Zc i_other = 0
                self._v_row(row, eye[m], end, Y)
                self._i_row(row, -zc[m], end, Y)
                self._v_row(row, -pm[m], other, Y)
                self._i_row(row, -(pm @ zc)[m], other, Y)

    def init_history(self, x):
        pass

    def transient_form(self, f_max: float | None = None) -> list[E.Element]:
        """The modal network (module notes); internal nodes ``{name}~...``."""
        from quirket.core import lossyline

        f_max = float(f_max or lossyline.F_MAX)
        n = self.nc
        a, ra = self.nodes[:n], self.nodes[n]
        b, rb = self.nodes[n + 1:2 * n + 1], self.nodes[2 * n + 1]
        w, lm, cm = self.p.modes()
        tv = np.linalg.inv(w).T  # V = tv V_m
        rm, rsm, gm = self.p.modal_loss(w)
        els: list[E.Element] = []
        tiny = 1e-9 * np.max(np.abs(tv))
        # modal loss keeps the diagonal; the rest of the DC resistance goes in at the ends,
        # half at each, so the DC path is exact (``modal_loss_coupling``)
        d_r = rm - np.diag(np.diag(rm))
        rest = tv @ d_r @ tv.T * self.length / 2
        lumped = bool(np.max(np.abs(rest)) > 1e-12 * max(1.0, float(np.max(np.abs(self.p.r)))))
        for end, pins, ref in (("A", a, ra), ("B", b, rb)):
            nodes = pins
            if lumped:
                nodes = [f"{self.name}~{end}p{k}" for k in range(n)]
                els.append(RMatrix(f"{self.name}~R{end}", pins, nodes, rest))
            chain = [ref] * n  # bottom of each conductor's winding chain
            for m in range(n):
                windings, turns = [(f"{self.name}~{end}m{m}", ref)], [1.0]
                for k in range(n):
                    if abs(tv[k, m]) <= tiny:
                        continue
                    last = all(abs(tv[k, j]) <= tiny for j in range(m + 1, n))
                    top = nodes[k] if last else f"{self.name}~{end}c{k}_{m}"
                    windings.append((top, chain[k]))
                    turns.append(float(tv[k, m]))
                    chain[k] = top
                els.append(E.IdealTransformer(f"{self.name}~X{end}{m}", windings, turns))
            for k in range(n):
                if chain[k] != nodes[k]:  # a conductor no mode reaches (cannot happen) stays open
                    raise ValueError(f"{self.name}: conductor {k + 1} has no mode")
        for m in range(n):
            pa, pb = f"{self.name}~Am{m}", f"{self.name}~Bm{m}"
            if self.p.lossless:
                tl = E.TLine(f"{self.name}~T{m}", pa, ra, pb, rb, math.sqrt(lm[m] / cm[m]),
                             self.length * math.sqrt(lm[m] * cm[m]))
                tl.propagate = True  # edges arriving at the far end get their own steps
                els.append(tl)
                continue
            model = ModeLine(max(rm[m, m], 0.0), float(lm[m]), max(gm[m, m], 0.0), float(cm[m]),
                             max(rsm[m, m], 0.0), self.p.tan_d)
            els += lossyline.elements(f"{self.name}~M{m}", pa, ra, pb, rb, model, self.length,
                                      f_max, propagate=True)
        for e in els:
            e.block = getattr(self, "block", None)
        return els

    def spice(self, nm):
        """SPICE text of the transient form."""
        return [ln for e in self.transient_form(getattr(self, "f_max", None)) for ln in e.spice(nm)]
