"""Envelope dynamics (M6 stage B3): the RF network integrated in time on its complex envelope.

Decision: vault/Milestones/M6-rf/Decisions/RF - envelope.md.

The quasi-static envelope (stage B1) re-solves the RF network at the carrier at each sample, so
it settles instantly. Here the envelope equations themselves are integrated: with x(t) the
phasors of the RF unknowns, the modified nodal equations at the carrier w_c become

    C dx/dt + (G + j w_c C) x + sum_e Y_e(w_c + Omega) x = b(t)

where G and C hold the lumped elements (exact) and Y_e is the frequency-domain stamp of every
other element (S-parameter blocks, switches, amplifiers, lines, ports). Each Y_e is replaced by
a rational function of the envelope variable s = j Omega fitted over the band
(:func:`quirket.rf.vectfit.fit_auto`, poles shared by all of an element's states), realised
with extra unknowns w (dw/dt = a w + x_col). Block states (switch throws, amplifier supply)
are read from the transient at every step, as in B1; an element keeps its poles across
states, so its internal state carries over a switch change. Second-order backward
differences (BDF2, L-stable: a switch that leaves a node nearly floating makes a stiff mode,
which trapezoidal steps would keep ringing), with a backward-Euler step after each state
change.
"""

from __future__ import annotations

import math

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from quirket.core.elements import Acc, SParamElement
from quirket.rf.vectfit import RationalFit, fit_auto, residues_for


def _stamp(e, w):
    y = Acc()
    e.stamp_ac(w, y)
    return y


def _entries(e, w_list):
    """{(row, col): array over w_list} of an element's frequency-domain stamp."""
    out: dict = {}
    for m, w in enumerate(w_list):
        y = _stamp(e, w)
        for r, c, v in zip(y.r, y.c, y.v, strict=True):
            arr = out.get((r, c))
            if arr is None:
                arr = out[(r, c)] = np.zeros(len(w_list), dtype=complex)
            arr[m] += v
    return out


class ElementModel:
    """One element's rational model: entries (row, col), shared poles, per-state residues."""

    def __init__(self, element, entries, poles, by_key, err):
        self.element = element
        self.entries = entries  # list of (r, c)
        self.poles = poles
        self.by_key = by_key  # key -> (residues (N, K), d (N,))
        self.err = err  # largest fit error over states (rms / max per entry)
        self.cols = sorted({c for _, c in entries})


def fit_elements(env, keys_times, wc, omega, tol, n_pole_keys=8):
    """Rational models of every element with a frequency-domain stamp, over ``omega`` (rad/s
    from the carrier), for each state key in ``keys_times`` ({key: a time in that state})."""
    w_list = wc + omega
    s = 1j * omega
    keys = list(keys_times)
    stamps = {}  # key -> {element index: entries}
    for key in keys:
        got = env.set_state(keys_times[key])
        assert got == key
        stamps[key] = {i: _entries(e, w_list) for i, e in enumerate(env.engine.el)}
    models = []
    for i, e in enumerate(env.engine.el):
        ent = sorted({rc for key in keys for rc in stamps[key][i]})
        if not ent:
            continue
        zero = np.zeros(omega.size, dtype=complex)
        per_key = {key: np.stack([stamps[key][i].get(rc, zero) for rc in ent], axis=1)
                   for key in keys}
        pick = keys if len(keys) <= n_pole_keys else [
            keys[j] for j in np.unique(np.linspace(0, len(keys) - 1, n_pole_keys).astype(int))]
        fit: RationalFit = fit_auto(s, np.hstack([per_key[k] for k in pick]), tol)
        by_key, err = {}, fit.rms_rel
        for key in keys:
            f = per_key[key]
            if fit.poles.size:
                res, d = residues_for(s, f, fit.poles)
                model = d[None, :] + (1.0 / (s[:, None] - fit.poles[None, :])) @ res.T
                sc = np.maximum(np.max(np.abs(f), axis=0), 1e-300)
                err = max(err, float(np.max(np.sqrt(np.mean(np.abs(model - f) ** 2, axis=0))
                                            / sc)))
            else:
                res, d = np.zeros((len(ent), 0), complex), f.mean(axis=0)
                sc = np.maximum(np.max(np.abs(f), axis=0), 1e-300)
                err = max(err, float(np.max(np.max(np.abs(f - d[None, :]), axis=0) / sc)))
            by_key[key] = (res, d)
        models.append(ElementModel(e, ent, fit.poles, by_key, err))
    return models


class _System:
    """Augmented envelope system for one carrier: unknowns [x (n), w (sum K_e * cols_e)]."""

    def __init__(self, engine, models, wc):
        self.n = engine.n
        self.models = models
        self.offsets = []
        k = self.n
        for m in models:
            self.offsets.append(k)
            k += m.poles.size * len(m.cols)
        self.size = k
        c0 = engine.C0.tocoo()
        g0 = engine.G0.tocoo()
        r = list(c0.row) + list(range(self.n, self.size))
        c = list(c0.col) + list(range(self.n, self.size))
        v = list(c0.data) + [1.0] * (self.size - self.n)
        self.C = sp.csr_matrix((np.asarray(v, dtype=complex), (r, c)),
                               shape=(self.size, self.size))
        # fixed part of G: lumped G + j w_c C, and the pole rows of every model
        gr = list(g0.row) + list(c0.row)
        gc = list(g0.col) + list(c0.col)
        gv = list(g0.data.astype(complex)) + list(1j * wc * c0.data)
        for m, off in zip(models, self.offsets, strict=True):
            nc = len(m.cols)
            for kk, a in enumerate(m.poles):
                for j, col in enumerate(m.cols):
                    wi = off + kk * nc + j
                    gr += [wi, wi]
                    gc += [wi, col]
                    gv += [-a, -1.0]
        self.G_fixed = sp.csr_matrix((np.asarray(gv, dtype=complex), (gr, gc)),
                                     shape=(self.size, self.size))
        self._g = {}
        self._lu = {}

    def lu(self, key, kind, dt):
        """LU of the step matrix: "dc" G, "be" C / dt + G, "bdf2" 3 C / (2 dt) + G."""
        got = self._lu.get((key, kind))
        if got is None:
            g = self.G(key)
            a = {"dc": g, "be": self.C / dt + g, "bdf2": 1.5 * self.C / dt + g}[kind]
            got = self._lu[(key, kind)] = spla.splu(a.tocsc())
        return got

    def G(self, key):
        g = self._g.get(key)
        if g is None:
            r, c, v = [], [], []
            for m, off in zip(self.models, self.offsets, strict=True):
                res, d = m.by_key[key]
                nc = len(m.cols)
                cidx = {col: j for j, col in enumerate(m.cols)}
                for n_e, (row, col) in enumerate(m.entries):
                    r.append(row)
                    c.append(col)
                    v.append(d[n_e])
                    for kk in range(m.poles.size):
                        r.append(row)
                        c.append(off + kk * nc + cidx[col])
                        v.append(res[n_e, kk])
            g = self.G_fixed + sp.csr_matrix((np.asarray(v, dtype=complex), (r, c)),
                                             shape=(self.size, self.size))
            self._g[key] = g = g.tocsc()
        return g


def integrate(env, dt: float, stop: float | None = None, fit_bw: float | None = None,
              tol: float = 1e-4, n_fit: int = 801):
    """Envelope transient of the RF network from 0 to ``stop`` (default: the run) at step
    ``dt``. ``fit_bw`` (Hz, default 0.5 / dt, at most 0.9 f_c and inside every S-parameter
    block's data) is the half-width of the band the element models are fitted over.
    Returns (t, xc (carriers, t, nodes), amps, keys, models per carrier)."""
    stop = float(env.res.stop if stop is None else stop)
    n_steps = math.ceil(stop / dt - 1e-9)
    t = np.arange(n_steps + 1) * dt
    keys = [env.set_state(float(x)) for x in t]
    # the step from t[i-1] to t[i] uses the states at its midpoint, so a change at t_e acts
    # from t_e on (not one step early)
    step_keys = [keys[0]] + [env.set_state(float(x) - 0.5 * dt) for x in t[1:]]
    first: dict = {}
    for x, k in zip(t, keys, strict=True):
        first.setdefault(k, float(x))
    for x, k in zip(t[1:] - 0.5 * dt, step_keys[1:], strict=True):
        first.setdefault(k, float(x))
    amps = np.array([[complex(s.amp(float(x))) for s in env.sources] for x in t]).reshape(
        t.size, len(env.sources))
    n_nodes = env.engine.n_nodes
    xc = np.zeros((len(env.carriers), t.size, n_nodes), dtype=complex)
    all_models = []
    lo_data, hi_data = 0.0, math.inf
    for e in env.engine.el:
        # data range of S-parameter blocks (a state-set block's own data is checked when it
        # is evaluated: its ``net`` only holds reference impedances)
        net = getattr(e, "net", None) if type(e) is SParamElement else None
        if net is not None and len(net.f):
            lo_data, hi_data = max(lo_data, float(net.f[0])), min(hi_data, float(net.f[-1]))
    for ci, fc in enumerate(env.carriers):
        bw = 0.5 / dt if fit_bw is None else float(fit_bw)
        bw = min(bw, 0.9 * fc, fc - lo_data, hi_data - fc)
        if bw <= 0:
            raise ValueError(f"carrier {fc:g} Hz is outside the S-parameter data")
        omega = 2 * math.pi * np.linspace(-bw, bw, n_fit)
        wc = 2 * math.pi * fc
        models = fit_elements(env, first, wc, omega, tol)
        all_models.append({"fit_bw_hz": bw, "models": models})
        sysm = _System(env.engine, models, wc)
        b = np.zeros((t.size, sysm.size), dtype=complex)
        for k, s in enumerate(env.sources):
            if fc not in s.f:
                continue
            p, n = s.ix
            if p >= 0:
                b[:, p] += amps[:, k] / s.z0
            if n >= 0:
                b[:, n] -= amps[:, k] / s.z0
        C = sysm.C.tocsc()
        lu = sysm.lu
        sk = step_keys
        z = lu(sk[0], "dc", dt).solve(b[0])
        z_old = None
        xc[ci, 0] = z[:n_nodes]
        for i in range(1, t.size):
            if z_old is None or sk[i] != sk[i - 1]:
                z_new = lu(sk[i], "be", dt).solve(C @ z / dt + b[i])
            else:
                z_new = lu(sk[i], "bdf2", dt).solve(C @ (2.0 * z - 0.5 * z_old) / dt + b[i])
            z_old, z = z, z_new
            xc[ci, i] = z[:n_nodes]
    env.set_state(float(t[-1]))
    return t, xc, amps, keys, all_models
