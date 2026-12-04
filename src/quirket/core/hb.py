"""Harmonic balance and the device-level circuit envelope.

Decision: vault/Milestones/M6-rf/Decisions/RF - harmonic balance.md.

Every unknown of the transient engine is held at ``N = 2 K + 1`` time samples over one period
``T = 1 / f0`` of a carrier (a collocation, or "time-sample", harmonic balance: the samples
carry harmonics 0 to ``K``). The equations at sample ``s`` are the transient engine's own:

    G x_s + (C x + q(x))' + i(x_s) + [frequency-domain elements] = b(t + s T / N)

with the fast-time derivative ``'`` taken spectrally (a circulant matrix ``D``). Each element
gives what it gives the transient: ``stamp_static`` (G, C), ``stamp_nl`` (current and its
Jacobian), ``stamp_q`` (charge and its Jacobian), ``stamp_tv`` (switch and driver states, held
over the period); elements that the transient runs by history (lines, S-parameter blocks) give
``stamp_ac`` at each harmonic instead. Newton solves all samples at once.

Steady state (:meth:`HarmonicBalance.steady`): the periodic solution of a circuit driven at
``f0`` and its harmonics, with source stepping when Newton needs it.

Envelope (:meth:`HarmonicBalance.envelope`): the multi-time form. The slow time steps in whole
carrier periods, so each step's samples keep the carrier's phase; the slow derivative of
``C x + q(x)`` is backward Euler or BDF2 on the samples. Sources are read at the absolute times
of each step's samples, so a tone near the carrier (an LO 1 kHz off, say) rotates its harmonic
from step to step, and baseband sources (audio, control lines) ride on harmonic 0. The digital
kernel runs between steps; analog-to-digital watches read harmonic 0 (the period's mean).

Choosing ``f0``: put the carrier on the strongest tone that drives a part hard (a mixer's LO):
its harmonics then stand still from step to step and Newton needs about two iterations; a weak
tone near it rotates on the envelope at the offset, which the slow step must resolve. With the
carrier on the weak tone instead, the hard-driven part moves every step (about 3x slower).

Limits: harmonics above ``K`` alias (choose ``K`` for the circuit's nonlinearity); one carrier
and its harmonics (a mixer whose LO and RF are unrelated needs the offset to ride on the
envelope, with the slow step fine enough for it); frequency-domain elements are quasi-static in
slow time; digital events land on slow steps, not between them.
"""

from __future__ import annotations

import math
import os

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from quirket.core import batch
from quirket.core.elements import Acc
from quirket.core.engine import ConvergenceError

_DEBUG = bool(os.environ.get("QUIRKET_HB_DEBUG"))
_SKIP = {"name", "nodes", "ix", "br", "limited"}


def _scalar_state(e) -> dict:
    """The element's scalar attributes (junction voltages it limits against, the amplifier's
    region): kept per sample, as each sample is its own Newton history."""
    return {k: v for k, v in vars(e).items()
            if k not in _SKIP and isinstance(v, (bool, int, float, str))}


def circulant(spectrum: np.ndarray) -> np.ndarray:
    """N x N real matrix of the operator y = ifft(H fft(x)) for a Hermitian spectrum H."""
    c = np.real(np.fft.ifft(spectrum))
    n = len(c)
    idx = (np.arange(n)[:, None] - np.arange(n)[None, :]) % n
    return c[idx]


class HBResult:
    """Samples over one period (or one period per envelope step) of every unknown."""

    def __init__(self, hb, times, samples):
        self.hb = hb
        self.times = np.asarray(times, dtype=float)
        self.samples = samples  # (n_steps, N, n_unknowns)

    def node(self, net: str) -> int:
        return self.hb.engine.index[net]

    def harmonics(self, net: str) -> np.ndarray:
        """(n_steps, K + 1) complex: harmonic 0 is the mean; harmonic k > 0 the peak phasor,
        v = Re{V_k exp(j k w0 t)}."""
        x = self.samples[:, :, self.node(net)]
        c = np.fft.fft(x, axis=1) / self.hb.N
        out = c[:, : self.hb.K + 1].copy()
        out[:, 1:] *= 2.0
        return out

    def dc(self, net: str) -> np.ndarray:
        return self.harmonics(net)[:, 0].real

    def amplitude(self, net: str, k: int = 1) -> np.ndarray:
        return np.abs(self.harmonics(net)[:, k])

    def waveform(self, net: str, step: int = -1):
        """(t, v) over the period of one step."""
        t = self.times[step] + np.arange(self.hb.N) * self.hb.T / self.hb.N
        return t, self.samples[step, :, self.node(net)]


class HarmonicBalance:
    """Harmonic balance on a transient :class:`~quirket.core.engine.Engine` (built by
    :meth:`quirket.core.circuit.Circuit.harmonic_balance`)."""

    def __init__(self, engine, f0: float, n_harm: int = 7, batched: bool = True):
        if f0 <= 0 or n_harm < 1:
            raise ValueError("harmonic balance: f0 > 0 and n_harm >= 1")
        self.engine = eng = engine
        self.f0, self.K = float(f0), int(n_harm)
        self.N = 2 * self.K + 1
        self.T = 1.0 / self.f0
        self.w0 = 2.0 * math.pi * self.f0
        m = np.fft.fftfreq(self.N, d=1.0 / self.N)
        self.D = circulant(1j * self.w0 * m)
        self.freq_el = [e for e in eng.el if (e.has_history or e.ac_only) and not e.nonlinear]
        self.tv_el = [e for e in eng.tv if e not in self.freq_el]
        # device types with a batched model run as groups (all instances at all samples in one
        # array call); anything else (amplifiers, regulators, user blocks) sample by sample
        self.groups, _rest = batch.group_elements(dict.fromkeys(list(eng.nl) + list(eng.q_el)))
        if not batched:
            self.groups = []
        grouped = {e for g in self.groups for e in g.el}
        q_set = set(eng.q_el)
        for g in self.groups:
            g.has_q = any(e in q_set for e in g.el)
        self.nl = [e for e in eng.nl if e not in grouped]
        self.q_el = [e for e in eng.q_el if e not in grouped]
        self.has_q = bool(self.q_el) or any(g.has_q for g in self.groups)
        self.state_el = list(dict.fromkeys(self.nl + self.q_el))
        self.xp = batch.array_module(self.N * sum(g.M for g in self.groups))
        self._fd = self._freq_blocks()
        self.stats = {"newton": 0, "steps": 0, "rejected": 0}
        self._lu, self._lu_a0 = None, None

    # linear part ------------------------------------------------------------------------------
    def _freq_blocks(self):
        """Circulant blocks of the elements solved in frequency (lines, S-parameter blocks)."""
        if not self.freq_el:
            return None
        vals: dict[tuple[int, int], np.ndarray] = {}
        for k in range(self.K + 1):
            y = Acc()
            for e in self.freq_el:
                e.stamp_ac(k * self.w0, y)
            for r, c, v in zip(y.r, y.c, y.v, strict=True):
                vals.setdefault((r, c), np.zeros(self.K + 1, dtype=complex))[k] += v
        n, N = self.engine.n, self.N
        rows, cols, data = [], [], []
        sidx = np.arange(N)
        for (r, c), yk in vals.items():
            spec = np.empty(N, dtype=complex)
            spec[: self.K + 1] = yk
            spec[self.K + 1:] = np.conj(yk[1:][::-1])
            spec[0] = spec[0].real
            blk = circulant(spec)
            rows.append(np.repeat(sidx * n + r, N))
            cols.append(np.tile(sidx * n + c, N))
            data.append(blk.ravel())
        return sp.csr_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                             shape=(n * N, n * N))

    def _linear(self, t, a0):
        eng, N = self.engine, self.N
        tv = Acc()
        for e in self.tv_el:
            e.stamp_tv(t, tv)
        G = eng.G0
        if tv.v:
            G = G + sp.csr_matrix((tv.v, (tv.r, tv.c)), shape=(eng.n, eng.n))
        eye = sp.identity(N, format="csr")
        A = sp.kron(eye, G) + sp.kron(sp.csr_matrix(self.D), eng.C0)
        if a0:
            A = A + sp.kron(eye, eng.C0 * a0)
        if self._fd is not None:
            A = A + self._fd
        return A.tocsr()

    def _sources(self, t):
        return np.array([self.engine._rhs(t + s * self.T / self.N) for s in range(self.N)])

    # nonlinear part ---------------------------------------------------------------------------
    def _nonlinear(self, X, states, a0):
        """Per sample: Jacobian and Norton terms of the nonlinear currents, and the charges.
        Returns (sparse Jacobian, f (N, n), q (N, n), Cq x (N, n), any junction limited)."""
        n, N = self.engine.n, self.N
        rows, cols, data = [], [], []
        f = np.zeros((N, n))
        q = np.zeros((N, n))
        cqx = np.zeros((N, n))
        limited = False
        W = self.D + a0 * np.eye(N)  # d/dt of the charge: spectral fast, a0 slow (own sample)
        base = np.arange(N)[:, None] * n
        # batched device groups
        if self.groups:
            xp = self.xp
            Xd = xp.asarray(X)
            subs, qsubs = [], []
            for g, st in zip(self.groups, states["grp"]):
                sb, lim = g.nl(xp, Xd, st)
                subs += sb
                limited = limited or lim
                if g.has_q:
                    qsubs += g.q(xp, Xd)
            fb, r, c, d = batch.norton(subs, N, n)
            f += fb
            rows.append((base + r[None, :]).ravel())
            cols.append((base + c[None, :]).ravel())
            data.append(d.ravel())
            if qsubs:
                qb, r, c, d = batch.charges(qsubs, N, n)
                q += qb
                np.add.at(cqx, (slice(None), r), d * X[:, c])
                self._charge_entries(W, r, c, d, rows, cols, data)
        # the rest, sample by sample
        el_states = states["el"]
        for s in range(N):
            for e in self.state_el:
                vars(e).update(el_states[s][e])
            g = Acc()
            for e in self.nl:
                e.stamp_nl(X[s], g, f[s])
                limited = limited or bool(getattr(e, "limited", False))
            if g.v:
                rows.append(s * n + np.asarray(g.r))
                cols.append(s * n + np.asarray(g.c))
                data.append(np.asarray(g.v, dtype=float))
            if self.q_el:
                cq = Acc()
                for e in self.q_el:
                    e.stamp_q(X[s], cq, q[s])
                if cq.v:
                    r, c, v = np.asarray(cq.r), np.asarray(cq.c), np.asarray(cq.v, dtype=float)
                    np.add.at(cqx[s], r, v * X[s][c])
                    self._charge_entries(W[:, [s]], r, c, v[None, :], rows, cols, data, s0=s)
            for e in self.state_el:
                el_states[s][e] = _scalar_state(e)
        if rows:
            J = sp.csr_matrix((np.concatenate(data), (np.concatenate(rows), np.concatenate(cols))),
                              shape=(n * N, n * N))
        else:
            J = sp.csr_matrix((n * N, n * N))
        return J, f, q, cqx, limited

    def _charge_entries(self, W, r, c, d, rows, cols, data, s0=0):
        """Jacobian entries of the charges' derivative: d (S, E) = dq/dx at samples s0.. (the
        columns of ``W``), entry (r, c); row sample s' gets W[s', s] d[s]."""
        n = self.engine.n
        Np, S = W.shape
        sp_ = np.arange(Np)[:, None, None]
        ss = (s0 + np.arange(S))[None, :, None]
        rows.append(np.broadcast_to(sp_ * n + r[None, None, :], (Np, S, len(r))).ravel())
        cols.append(np.broadcast_to(ss * n + c[None, None, :], (Np, S, len(c))).ravel())
        data.append((W[:, :, None] * d[None, :, :]).ravel())

    def _charge(self, Xs):
        """Charges q(x) (N, n) of the nonlinear elements (no state: the charge models do not
        limit)."""
        n, N = self.engine.n, self.N
        Q = np.zeros((N, n))
        if self.groups:
            Xd = self.xp.asarray(Xs)
            qsubs = [qs for g in self.groups if g.has_q for qs in g.q(self.xp, Xd)]
            if qsubs:
                Q += batch.charges(qsubs, N, n)[0]
        for s in range(N):
            for e in self.q_el:
                e.stamp_q(Xs[s], Acc(), Q[s])
        return Q

    def _newton(self, t, X0, states, B, a0=0.0, hist=None, max_iter=None, reuse=False):
        """Solve one period at slow time ``t``: ``hist`` (N, n) is the slow-derivative history
        (from the caller's integration formula), None for the steady state.

        With ``reuse`` the last factorisation is kept while it converges well (a chord
        iteration: the residual is always the true one, only the matrix is old), and refactored
        when an iteration fails to halve the error; envelope steps change little from one to
        the next, and the factorisation is most of a step's cost."""
        eng, opt = self.engine, self.engine.opt
        n, N = eng.n, self.N
        L = self._linear(t, a0)
        X = X0.copy()
        max_iter = max_iter or opt.max_newton
        lu = self._lu if reuse and self._lu is not None and self._lu_a0 == a0 else None
        prev = math.inf
        with np.errstate(over="ignore", invalid="ignore"):
            for it in range(max_iter):
                J, f, q, cqx, limited = self._nonlinear(X, states, a0)
                rhs = B - f
                if self.has_q:
                    dq = q - cqx
                    rhs = rhs - self.D @ dq - a0 * dq
                if hist is not None:
                    rhs = rhs - hist
                A = (L + J).tocsc()
                if not reuse:
                    lu = None  # full Newton: a new factorisation every iteration
                fresh = lu is None
                try:
                    if fresh:
                        lu = spla.splu(A)
                        self._lu, self._lu_a0 = lu, a0
                        self.stats["factor"] = self.stats.get("factor", 0) + 1
                    x = X.ravel()
                    res = rhs.ravel() - A @ x
                    d = lu.solve(res)
                    # one step of iterative refinement: a node held only by a tiny conductance
                    # at harmonic 0 (a floating island's tie) otherwise chatters at roundoff
                    d = d + lu.solve(res - A @ d)
                except RuntimeError as err:  # singular
                    raise ConvergenceError(f"harmonic balance: singular matrix at t={t:.6g}") \
                        from err
                Xn = (x + d).reshape(N, n)
                self.stats["newton"] += 1
                if not np.all(np.isfinite(Xn)):
                    if not fresh:
                        lu = None
                        continue
                    raise ConvergenceError(f"harmonic balance diverged at t={t:.6g}")
                dx = np.abs(Xn - X)
                tol = opt.reltol * np.maximum(np.abs(Xn), np.abs(X)) + opt.abstol_v
                ratio = float(np.max(dx / tol))
                if _DEBUG:
                    print(f"t={t:.4g} it={it} fresh={fresh} ratio={ratio:.3g} limited={limited}")
                if not fresh and ratio > 1.0 and ratio > 0.5 * prev:
                    lu = None  # the old matrix no longer converges: discard, refactor
                    continue
                # a chord iteration converges only linearly, at rate rho: the error left after
                # an update of size `ratio` is about ratio * rho / (1 - rho), so it is accepted
                # only when that is inside the tolerance too, not just the update
                rho = ratio / prev if prev > 0 else 0.0
                left = ratio * rho / (1.0 - rho) if rho < 1.0 else math.inf
                prev = ratio
                X = Xn
                if it > 0 and ratio <= 1.0 and not limited and (fresh or left <= 1.0):
                    return X
        raise ConvergenceError(f"harmonic balance: Newton did not converge at t={t:.6g}")

    def _fresh_states(self):
        """Per-sample Newton histories: scalar attributes of the elements run one at a time,
        (N, M) arrays of each batched group's junction voltages."""
        base = {e: _scalar_state(e) for e in self.state_el}
        return {"el": [{e: dict(v) for e, v in base.items()} for _ in range(self.N)],
                "grp": [{k: self.xp.asarray(v) for k, v in g.state0(self.N).items()}
                        for g in self.groups]}

    @staticmethod
    def _copy_states(states):
        return {"el": [{e: dict(v) for e, v in st.items()} for st in states["el"]],
                "grp": [{k: v.copy() for k, v in st.items()} for st in states["grp"]]}

    # analyses ---------------------------------------------------------------------------------
    def steady(self, t: float = 0.0, x_op=None, steps=(1.0,)) -> HBResult:
        """Periodic steady state with the sources as they are at slow time ``t`` (digital side
        settled, switches in their state then). Starts from the DC operating point and steps
        the sources' periodic part up (``steps``, then halving) if Newton needs it."""
        eng = self.engine
        if x_op is None:
            x_op = eng.operating_point()
        for e in eng.el:
            e.t_ac = float(t)
        B = self._sources(t)
        b_dc = B.mean(axis=0)
        X = np.tile(x_op, (self.N, 1))
        states = self._fresh_states()
        done, alphas = 0.0, list(steps)
        while alphas:
            a = alphas[0]
            Ba = b_dc + a * (B - b_dc)
            saved = self._copy_states(states)
            try:
                X = self._newton(t, X, states, Ba)
                done = a
                alphas.pop(0)
            except ConvergenceError:
                states = saved
                mid = 0.5 * (done + a)
                if mid - done < 1e-4:
                    raise
                alphas.insert(0, mid)
        return HBResult(self, [t], X[None])

    def envelope(self, stop: float, step: float, x0: HBResult | None = None, method="gear2",
                 on_step=None, reuse: bool = True) -> HBResult:
        """Run the envelope from 0 to ``stop`` in slow steps of up to ``step`` (whole carrier
        periods). A step whose Newton fails is retried at a quarter of its length (down to one
        period) and the step grows back by doubling, so a fast event (a rail switching, the
        logic settling after t = 0) is taken in short steps. ``x0``: the starting periodic
        state (default: :meth:`steady` at 0).

        ``reuse`` (default) keeps the Jacobian's factorisation from step to step while it still
        converges (see :meth:`_newton`): consecutive slow steps change little, so most steps
        need no new factorisation. The residual is always the true one, so the answer is the
        same to the Newton tolerance; ``reuse=False`` refactors every iteration."""
        if method not in ("be", "gear2"):
            raise ValueError("envelope method is 'be' or 'gear2'")
        eng, kernel = self.engine, self.engine.kernel
        n_max = max(1, round(step / self.T))
        n_stop = math.floor(stop / self.T + 1e-9)
        if x0 is None:
            x0 = self.steady(0.0)
        X = x0.samples[-1].copy()
        states = self._fresh_states()
        self._lu, self._lu_a0 = None, None

        def charge(Xs):
            Q = np.asarray((eng.C0 @ Xs.T).T)
            if self.has_q:
                Q = Q + self._charge(Xs)
            return Q

        times, out = [0.0], [X.copy()]
        Q1, Q0, h_prev, X_prev = charge(X), None, None, None
        k_now, n_h = 0, 1  # periods done; periods in the next step (start short)
        t = 0.0
        x_mean = X.mean(axis=0)
        while k_now < n_stop:
            n_h = min(n_h, n_max, n_stop - k_now)
            h = n_h * self.T
            t1 = (k_now + n_h) * self.T
            kernel.run_until(t1)
            for e in eng.el:
                e.t_ac = t1
            B = self._sources(t1)
            if method == "gear2" and Q0 is not None:
                h0 = h_prev
                a0 = (2 * h + h0) / (h * (h + h0))
                a1 = -(h + h0) / (h * h0)
                a2 = h / (h0 * (h + h0))
                hist = a1 * Q1 + a2 * Q0
            else:
                a0 = 1.0 / h
                hist = -Q1 / h
            saved = self._copy_states(states)
            # predictor: the last two steps' samples extrapolated (fewer Newton iterations)
            Xg = X if X_prev is None else X + (X - X_prev) * (h / h_prev)
            try:
                try:
                    Xn = self._newton(t1, Xg, states, B, a0=a0, hist=hist, reuse=reuse)
                except ConvergenceError:
                    if X_prev is None:
                        raise
                    states = self._copy_states(saved)
                    # the fallback is full Newton: a stale factorisation is never the reason a
                    # step is rejected
                    Xn = self._newton(t1, X, states, B, a0=a0, hist=hist)
            except ConvergenceError:
                self.stats["rejected"] += 1
                states = saved
                if n_h == 1:
                    raise
                n_h = max(1, n_h // 4)
                continue
            X_prev, X = X, Xn
            Q0, Q1, h_prev = Q1, charge(X), h
            xm = X.mean(axis=0)
            eng._check_watches(t, t1, x_mean, xm)
            x_mean, t, k_now = xm, t1, k_now + n_h
            self.stats["steps"] += 1
            times.append(t1)
            out.append(X.copy())
            if on_step:
                on_step(t1, X)
            n_h *= 2
        return HBResult(self, times, np.array(out))
