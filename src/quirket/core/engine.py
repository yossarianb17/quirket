"""Transient engine: MNA with implicit variable-step integration, Newton, breakpoints and events.

Decision: vault/Milestones/M0-setup/Decisions/Core - solver.md (option B).

* Integration: trapezoidal (default) or Gear-2 (BDF2, variable-step coefficients); backward
  Euler for the first step after every breakpoint, as SPICE does.
* Step control: local truncation error from the difference between a polynomial predictor and
  the corrector (Milne's device), on node voltages and inductor currents.
* Breakpoints: PWL corners, driver ramp ends and every digital event time are landed exactly.
* Analog-to-digital watches interpolate their crossing time inside the accepted step.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from quirket.core import progress
from quirket.core.elements import GROUND, Acc, Element

DENSE_LIMIT = 120


class ConvergenceError(RuntimeError):
    pass


class Watch:
    """Threshold crossing with hysteresis on v(p) - v(n)."""

    def __init__(self, p: int, n: int, high: float, low: float, on_change, init=None, name=""):
        self.p, self.n, self.high, self.low = p, n, high, low
        self.on_change, self.init, self.name = on_change, init, name
        self.state = None
        self.crossings: list[tuple[float, int]] = []

    def value(self, x):
        return (x[self.p] if self.p >= 0 else 0.0) - (x[self.n] if self.n >= 0 else 0.0)


class Options:
    def __init__(self, method="trap", reltol=1e-3, abstol_v=1e-6, abstol_i=1e-9, max_step=None,
                 first_step=1e-12, max_newton=60, gmin=1e-12, lte_factor=1.0, settle_logic=False,
                 digital_lookahead=True, line_fmax=None):
        if method not in ("trap", "gear2"):
            raise ValueError("method is 'trap' or 'gear2'")
        self.method, self.reltol, self.abstol_v, self.abstol_i = method, reltol, abstol_v, abstol_i
        self.max_step, self.first_step, self.max_newton = max_step, first_step, max_newton
        self.gmin, self.lte_factor = gmin, lte_factor
        # True: digital events that change nothing analog do not stop the analog step
        # (Engine.run, "digital lookahead"); False: every event time is a breakpoint.
        self.digital_lookahead = bool(digital_lookahead)
        self.settle_logic = bool(settle_logic)  # start from a DC point the logic agrees with
        # lossy lines in a transient: fitted up to this frequency (quirket.core.lossyline)
        self.line_fmax = line_fmax


class Engine:
    def __init__(self, elements: list[Element], node_names: list[str], kernel, watches, options):
        self.el = elements
        self.node_names = node_names
        self.n_nodes = len(node_names)
        self.index = {n: i for i, n in enumerate(node_names)}
        k = self.n_nodes
        for e in elements:
            e.bind(self.index, k)
            k += e.n_branch
        self.n = k
        self.kernel = kernel
        self.watches: list[Watch] = watches
        self.opt = options
        G, C = Acc(), Acc()
        for e in elements:
            e.stamp_static(G, C)
        for i in range(self.n_nodes):
            G.add(i, i, options.gmin)
        shape = (self.n, self.n)
        self.G0 = sp.csr_matrix((G.v, (G.r, G.c)), shape=shape)
        self.C0 = sp.csr_matrix((C.v, (C.r, C.c)), shape=shape)
        self.tv = [e for e in elements if e.time_varying]
        self.nl = [e for e in elements if e.nonlinear]
        self.src = [e for e in elements if e.has_rhs]
        self.hist_el = [e for e in elements if e.has_history]
        self.q_el = [e for e in elements if e.has_charge]  # nonlinear charge (junction caps)
        lte_br = [i for e in elements for i in e.lte_branches]
        self.lte_idx = np.array(list(range(self.n_nodes)) + lte_br, dtype=int)
        self.lte_abs = np.array([options.abstol_v] * self.n_nodes + [options.abstol_i] * len(lte_br))
        self.dyn = np.asarray(abs(self.C0).sum(axis=0) > 0).ravel().astype(float)
        self.static_bps = sorted({t for e in elements for t in e.breakpoints() if t > 0})
        self.dense = self.n <= DENSE_LIMIT
        if self.dense:
            self.G0d, self.C0d = self.G0.toarray(), self.C0.toarray()
        self.limiter: dict[int, int] = {}  # unknown index -> LTE rejections it caused
        self.stats = {"steps": 0, "rejected": 0, "newton": 0, "breakpoints": 0,
                      "digital_events": 0, "cut_steps": 0, "probe_solves": 0}
        self._touch = math.inf  # earliest t_start of an analog change made by a digital event
        for e in elements:
            e.notify = self._on_touch

    # linear algebra -----------------------------------------------------------------------
    def _matrix(self, a0, t, G_extra: Acc, dc=False):
        tv = Acc()
        for e in self.tv:
            e.stamp_tv(t, tv)
        r = tv.r + G_extra.r
        c = tv.c + G_extra.c
        v = tv.v + G_extra.v
        if self.dense:
            A = self.G0d + a0 * self.C0d if a0 else self.G0d.copy()
            np.add.at(A, (np.asarray(r, dtype=int), np.asarray(c, dtype=int)), v)
            return A
        A = self.G0 + a0 * self.C0 if a0 else self.G0
        if v:
            A = A + sp.csr_matrix((v, (r, c)), shape=(self.n, self.n))
        return A.tocsc()

    def _solve(self, A, rhs):
        if self.dense:
            return np.linalg.solve(A, rhs)
        return spla.splu(A).solve(rhs)

    def _rhs(self, t, dc=False):
        b = np.zeros(self.n)
        for e in self.src:
            if dc:
                e.rhs_dc(b)
            else:
                e.rhs(t, b)
        return b

    def charges(self, x):
        """Nonlinear charge vector q(x) and its Jacobian dq/dx (an Acc) of the charge elements."""
        q = np.zeros(self.n)
        cq = Acc()
        for e in self.q_el:
            e.stamp_q(x, cq, q)
        return q, cq

    def _newton(self, t, a0, hist_term, x_guess, dc=False, q_hist=None):
        """Solve the step's equations. Nonlinear charges q(x) (``stamp_q``) enter as
        ``a0 q(x) + q_hist`` (``q_hist`` from the integration history), linearised each
        iteration: ``a0 dq/dx`` joins the matrix, ``a0 (q - dq/dx x)`` the right side."""
        b = self._rhs(t, dc)
        if hist_term is not None:
            b = b - hist_term
        use_q = bool(self.q_el) and a0 and q_hist is not None
        if use_q:
            b = b - q_hist
        x = x_guess.copy()
        if not self.nl and not use_q:
            A = self._matrix(a0, t, Acc(), dc)
            self.stats["newton"] += 1
            return self._solve(A, b)
        # an iterate may wander far (internal transistor nodes, 1e40 V and more) before the
        # junction limits bring it back: overflow there is not an error, non-convergence is
        with np.errstate(over="ignore", invalid="ignore"):
            for it in range(self.opt.max_newton):
                Gn = Acc()
                f = np.zeros(self.n)
                for e in self.nl:
                    e.stamp_nl(x, Gn, f)
                if use_q:
                    q, cq = self.charges(x)
                    Cx = (sp.csr_matrix((cq.v, (cq.r, cq.c)), shape=(self.n, self.n))
                          if cq.v else None)
                    f = f + a0 * (q - (Cx @ x if Cx is not None else 0.0))
                    Gn.r += cq.r
                    Gn.c += cq.c
                    Gn.v += [a0 * v for v in cq.v]
                A = self._matrix(a0, t, Gn, dc)
                x_new = self._solve(A, b - f)
                self.stats["newton"] += 1
                dx = np.abs(x_new - x)
                tol = self.opt.reltol * np.maximum(np.abs(x_new), np.abs(x)) + self.opt.abstol_v
                x = x_new
                if it > 0 and np.all(dx <= tol) and not any(getattr(e, "limited", False)
                                                            for e in self.nl):
                    return x
        raise ConvergenceError(f"Newton did not converge at t={t:.6g}")

    # DC operating point ------------------------------------------------------------------------
    def dc(self):
        for e in self.hist_el:
            e.dc = True
        x0 = np.zeros(self.n)
        try:
            x = self._newton(0.0, 0.0, None, x0, dc=True)
        except ConvergenceError:
            # gmin stepping
            g_save = self.opt.gmin
            x = x0
            for g in (1e-2, 1e-4, 1e-6, 1e-8, 1e-10):
                self._set_gmin(g)
                x = self._newton(0.0, 0.0, None, x, dc=True)
            self._set_gmin(g_save)
            x = self._newton(0.0, 0.0, None, x, dc=True)
        for e in self.hist_el:
            e.dc = False
        return x

    def linearise_at(self, t: float, x0=None):
        """The DC point with every time-varying element (switch, driver stage) and source in
        the state it has at time ``t`` of a run, solved from ``x0`` (the run's solution at t);
        AC analysis then uses those states (``t_ac``). Capacitors are open and inductors short,
        as at any operating point, so a rail still discharging at t is taken as settled."""
        for e in self.el:
            e.t_ac = float(t)
        for e in self.hist_el:
            e.dc = True
        x0 = np.zeros(self.n) if x0 is None else np.asarray(x0, dtype=float)
        try:
            try:
                x = self._newton(t, 0.0, None, x0, dc=False)
            except ConvergenceError:
                g_save, x = self.opt.gmin, x0
                for g in (1e-2, 1e-4, 1e-6, 1e-8, 1e-10):
                    self._set_gmin(g)
                    x = self._newton(t, 0.0, None, x, dc=False)
                self._set_gmin(g_save)
                x = self._newton(t, 0.0, None, x, dc=False)
        finally:
            for e in self.hist_el:
                e.dc = False
        return x

    def _set_gmin(self, g):
        d = sp.lil_matrix((self.n, self.n))
        for i in range(self.n_nodes):
            d[i, i] = g - self.opt.gmin
        self.G0 = (self.G0 + d).tocsr()
        if self.dense:
            self.G0d = self.G0.toarray()
        self.opt.gmin = g

    # AC (small-signal, frequency domain) -----------------------------------------------------
    SETTLE_GAP = 100e-9  # logic events closer than this to the last are part of settling
    SETTLE_SPAN = 1e-6  # and settling takes no longer than this

    def settled_dc(self):
        """The DC operating point. With ``settle_logic`` (off by default: a run then starts
        as the board powers up, the logic switching just after t = 0), the logic settled on it: the logic runs (its gate
        delays) and the analog-to-digital watches read the DC point, round by round, until
        nothing changes; then the clock is moved back to 0, so the run starts from a state the
        logic agrees with (a rail switched by a gate is on at t = 0, not switching on just
        after). Events more than SETTLE_GAP after the last, or past SETTLE_SPAN, are left to
        the run. Driver stages take their levels at once while settling (not yet started)."""
        kernel = self.kernel
        kernel.run_until(0.0)
        x = self.dc()
        if not self.opt.settle_logic:
            return x
        t_end = 0.0
        for _ in range(200):
            fired = False
            for w in self.watches:
                v = w.value(x)
                new = 1 if v > w.high else 0 if v < w.low else w.state
                if new is None:
                    new = w.init if w.init is not None else 0
                if new != w.state:
                    w.state = new
                    kernel.now = t_end
                    w.on_change(new, t_end)
                    fired = True
            nxt = kernel.next_time()
            if nxt <= t_end + 1e-18:
                kernel.run_until(t_end)
            elif nxt <= min(t_end + self.SETTLE_GAP, self.SETTLE_SPAN):
                t_end = nxt
                kernel.run_until(t_end)
            elif not fired:
                break
            x = self.dc_from(x)
        for w in self.watches:  # the run sets them afresh from the DC point
            w.state = None
        kernel.rewind(t_end)
        return x

    def dc_from(self, x0):
        for e in self.hist_el:
            e.dc = True
        try:
            return self._newton(0.0, 0.0, None, x0, dc=True)
        except ConvergenceError:
            return self.dc()
        finally:
            for e in self.hist_el:
                e.dc = False

    def operating_point(self):
        """Settle the digital side at t = 0 and solve the DC operating point."""
        x = self.settled_dc()
        for e in self.tv:
            if hasattr(e, "started"):
                e.started = True
        return x

    def ac(self, freqs, rhs, extra: Acc | None = None, x_op=None):
        """Solve ``(G + G_nl(x_op) + j w C + stamp_ac(w) + extra) x = rhs`` at each frequency.

        ``rhs`` is (n, k) for k excitations; returns (n_freq, n, k) complex and the operating
        point. Sources are zero (small-signal); nonlinear elements are linearised at ``x_op``.
        Decision: vault/Milestones/M6-rf/Decisions/RF - AC and S-parameter analysis.md.
        """
        if x_op is None:
            x_op = self.operating_point()
        matrix = self.small_signal(x_op, extra)
        rhs = np.asarray(rhs, dtype=complex)
        out = np.empty((len(freqs), self.n, rhs.shape[1]), dtype=complex)
        for k, fr in enumerate(freqs):
            a = matrix(2.0 * math.pi * float(fr))
            if self.dense:
                out[k] = np.linalg.solve(a.toarray(), rhs)
            else:
                out[k] = spla.splu(a.tocsc()).solve(rhs)
        return out, x_op

    def _on_touch(self, t_start: float):
        self._touch = min(self._touch, float(t_start))

    def small_signal(self, x_op, extra: Acc | None = None):
        """``A(w)``: the small-signal matrix at angular frequency ``w`` (sparse, complex),
        nonlinear elements linearised at ``x_op`` (AC, S-parameters and noise share it)."""
        gn = Acc()
        f_dummy = np.zeros(self.n)
        for e in self.nl:
            if not e.dc_only:
                e.stamp_nl(x_op, gn, f_dummy)
        base = self.G0 + sp.csr_matrix((gn.v, (gn.r, gn.c)), shape=(self.n, self.n))
        _, cq = self.charges(x_op)  # small-signal capacitances of nonlinear charges
        Cq = sp.csr_matrix((cq.v, (cq.r, cq.c)), shape=(self.n, self.n)) if cq.v else None
        if extra is not None and extra.v:
            base = base + sp.csr_matrix((extra.v, (extra.r, extra.c)), shape=(self.n, self.n))
        C = self.C0 if Cq is None else self.C0 + Cq
        # an element marked dc_only (an RF block's own supply draw) sets the operating point
        # but is no part of the small-signal response: take its static stamps back out
        dc_g, dc_c = Acc(), Acc()
        for e in self.el:
            if e.dc_only:
                e.stamp_static(dc_g, dc_c)
        if dc_g.v:
            base = base - sp.csr_matrix((dc_g.v, (dc_g.r, dc_g.c)), shape=(self.n, self.n))
        if dc_c.v:
            C = C - sp.csr_matrix((dc_c.v, (dc_c.r, dc_c.c)), shape=(self.n, self.n))
        base = base.astype(complex)

        def matrix(w):
            y = Acc()
            for e in self.el:
                if e.dc_only:
                    continue
                e.stamp_ac(w, y)
            a = base + 1j * w * C
            if y.v:
                a = a + sp.csr_matrix((np.asarray(y.v, dtype=complex), (y.r, y.c)),
                                      shape=(self.n, self.n))
            return a

        return matrix

    # breakpoints ---------------------------------------------------------------------------------
    def _next_bp(self, t):
        tn = math.inf
        eps = 1e-15 + 1e-12 * abs(t)
        import bisect

        k = bisect.bisect_right(self.static_bps, t + eps)
        if k < len(self.static_bps):
            tn = self.static_bps[k]
        for e in self.tv:
            tb = e.next_breakpoint(t + eps)
            tn = min(tn, tb)
        if not self.opt.digital_lookahead:
            te = self.kernel.next_time()
            if t + eps < te < tn:
                tn = te
        return tn

    # main loop ---------------------------------------------------------------------------------
    def run(self, stop, record_idx, on_accept=None):
        opt = self.opt
        kernel = self.kernel
        x = self.settled_dc()
        for e in self.tv:
            if hasattr(e, "started"):
                e.started = True
        self._x = x
        idx = self.index

        def probe(net):
            if net in GROUND:
                return 0.0
            i = idx.get(net)
            return float(self._x[i]) if i is not None else None

        kernel.probe = probe
        for e in self.hist_el:
            e.init_history(x)
        t = 0.0
        for w in self.watches:
            v = w.value(x)
            w.state = 1 if v > w.high else 0 if v < w.low else (w.init if w.init is not None else 0)
            w.crossings.append((0.0, w.state))
            kernel.now = 0.0
            w.on_change(w.state, 0.0)
        kernel.run_until(0.0)

        h_max = opt.max_step or stop / 50.0
        for e in self.el:
            h_max = min(h_max, e.max_step())
        times = [0.0]
        rec = [x[record_idx].copy()]
        xdot = np.zeros(self.n)
        qx = self.charges(x)[0] if self.q_el else None  # nonlinear charge history
        qdot = np.zeros(self.n)
        q_prev = None
        hist = deque([(0.0, x.copy())], maxlen=3)
        order1 = True  # first step after a breakpoint uses backward Euler
        h = min(opt.first_step, h_max)
        h_prev = None
        x_prev = None
        self.engine_state = self._state = {"t": 0.0, "h": h}
        while t < stop * (1 - 1e-12):
            self._state["t"], self._state["h"] = t, h
            t_bp = min(self._next_bp(t), stop)
            hit_bp = False
            if t + h >= t_bp - 1e-15 * max(1.0, t_bp) or t + h * 1.01 > t_bp:
                h = t_bp - t
                hit_bp = True
            t1 = t + h

            def coeffs(h, order1=order1, h_prev=h_prev, x=x, x_prev=x_prev, xdot=xdot, qx=qx,
                       q_prev=q_prev, qdot=qdot):
                """Integration coefficients of a step of length h from (t, x)."""
                qh = None
                if order1 or h_prev is None or (opt.method == "gear2" and h > 20 * h_prev):
                    a0 = 1.0 / h
                    hterm = -x / h
                    if qx is not None:
                        qh = -qx / h
                elif opt.method == "trap":
                    a0 = 2.0 / h
                    hterm = -(2.0 / h) * x - xdot
                    if qx is not None:
                        qh = -(2.0 / h) * qx - qdot
                else:
                    h0 = h_prev
                    a0 = (2 * h + h0) / (h * (h + h0))
                    a1 = -(h + h0) / (h * h0)
                    a2 = h / (h0 * (h + h0))
                    hterm = a1 * x + a2 * x_prev
                    if qx is not None:
                        qh = a1 * qx + a2 * (q_prev if q_prev is not None else qx)
                return a0, hterm, qh

            a0, hterm, qh = coeffs(h)
            ch = self.C0 @ hterm
            try:
                x1 = self._newton(t1, a0, ch, x, q_hist=qh)
            except (ConvergenceError, np.linalg.LinAlgError, RuntimeError):
                self.stats["rejected"] += 1
                h /= 8.0
                if h < 1e-18:
                    raise ConvergenceError(f"time step too small at t={t:.6g}")
                continue
            # local truncation error ------------------------------------------------------------
            ratio = 0.0
            if len(hist) < 2 and h > 10 * opt.first_step:
                # First step after a breakpoint: no history to predict from, so check it by
                # step doubling (two backward-Euler half steps); a too-long first step would
                # otherwise go unchecked across a source's corner (vault lesson "Unchecked
                # first step after a breakpoint").
                try:
                    hh = h / 2.0
                    qa = -qx / hh if qx is not None else None
                    xm = self._newton(t + hh, 1.0 / hh, self.C0 @ (-x / hh), x, q_hist=qa)
                    qm = self.charges(xm)[0] if qx is not None else None
                    qb = -qm / hh if qm is not None else None
                    x2 = self._newton(t1, 1.0 / hh, self.C0 @ (-xm / hh), xm, q_hist=qb)
                except (ConvergenceError, np.linalg.LinAlgError, RuntimeError):
                    self.stats["rejected"] += 1
                    h /= 8.0
                    continue
                err = np.abs(x2 - x1)[self.lte_idx] * opt.lte_factor
                mag = np.maximum(np.abs(x2), np.abs(x))[self.lte_idx]
                nv = self.n_nodes
                scale = np.empty_like(mag)
                scale[:nv] = mag[:nv].max() if nv else 0.0
                if len(mag) > nv:
                    scale[nv:] = mag[nv:].max()
                q_ = err / (opt.reltol * scale + self.lte_abs)
                ratio = float(np.max(q_)) if q_.size else 0.0
                if ratio > 1.0:
                    self.stats["rejected"] += 1
                    k = int(self.lte_idx[int(np.argmax(q_))])
                    self.limiter[k] = self.limiter.get(k, 0) + 1
                    h = h * max(0.1, 0.9 * ratio ** (-0.5))
                    continue
                x1 = x2  # the two half steps are the more accurate result
            elif len(hist) >= 2 and hist[-1][0] > hist[-2][0]:
                ts = [p[0] for p in hist]
                xs = [p[1][self.lte_idx] for p in hist]
                if len(hist) >= 3 and not order1 and len({p[0] for p in hist}) == 3:
                    t0_, t1_, t2_ = ts[-3], ts[-2], ts[-1]
                    l0 = (t1 - t1_) * (t1 - t2_) / ((t0_ - t1_) * (t0_ - t2_))
                    l1 = (t1 - t0_) * (t1 - t2_) / ((t1_ - t0_) * (t1_ - t2_))
                    l2 = (t1 - t0_) * (t1 - t1_) / ((t2_ - t0_) * (t2_ - t1_))
                    xp = l0 * xs[-3] + l1 * xs[-2] + l2 * xs[-1]
                    cfac = 1.0 / 13.0 if opt.method == "trap" else 2.0 / 11.0
                    p = 3
                else:
                    t1_, t2_ = ts[-2], ts[-1]
                    xp = xs[-1] + (xs[-1] - xs[-2]) * (t1 - t2_) / (t2_ - t1_)
                    cfac = 0.5
                    p = 2
                xc = x1[self.lte_idx]
                lte = cfac * np.abs(xc - xp) * opt.lte_factor
                # Relative part scales with the largest value of the same kind (node voltages,
                # inductor currents), not each unknown's own size: internal nodes of a loss
                # ladder sit at millivolts and would otherwise force 0.1 ns steps (vault lesson
                # "Per-node relative LTE tolerance starves small nodes").
                mag = np.maximum(np.abs(xc), np.abs(xs[-1]))
                nv = self.n_nodes
                scale = np.empty_like(mag)
                scale[:nv] = mag[:nv].max() if nv else 0.0
                if len(mag) > nv:
                    scale[nv:] = mag[nv:].max()
                tol = opt.reltol * scale + self.lte_abs
                q = lte / tol
                ratio = float(np.max(q)) if q.size else 0.0
                if ratio > 1.0 and h > opt.first_step * 1e-3:
                    self.stats["rejected"] += 1
                    k = int(self.lte_idx[int(np.argmax(q))])
                    self.limiter[k] = self.limiter.get(k, 0) + 1
                    h = h * max(0.2, 0.9 * ratio ** (-1.0 / p))
                    continue
            # digital events inside the step --------------------------------------------------
            touched_end = False
            if opt.digital_lookahead:
                t_end, x_end, touched_end = self._digital_in_step(t, t1, x, x1, coeffs)
                if t_end < t1:
                    self.stats["cut_steps"] += 1
                    if x_end is None:  # the step is cut at its start: nothing analog moved
                        x1 = x
                    else:
                        h = t_end - t
                        a0, hterm, qh = coeffs(h)
                        x1 = x_end
                    t1 = t_end
                    hit_bp = hit_bp and t_end >= t_bp
                if touched_end:
                    hit_bp = True
                if t1 <= t:  # zero-length: a digital event at t changed the analog side
                    order1 = True
                    hist = deque([(t, x.copy())], maxlen=3)
                    h = max(min(h, opt.first_step * 1000), opt.first_step)
                    self.stats["breakpoints"] += 1
                    continue
            # accept --------------------------------------------------------------------------
            xdot = (a0 * x1 + hterm) * self.dyn
            if qx is not None:
                q1 = self.charges(x1)[0]
                qdot = a0 * q1 + qh
                q_prev, qx = qx, q1
            x_prev, x = x, x1
            self._x = x
            h_prev = h
            for e in self.hist_el:
                e.accept(t1, x)
            if not opt.digital_lookahead:
                self._check_watches(t, t1, x_prev, x)
            t = t1
            self.stats["steps"] += 1
            times.append(t)
            rec.append(x[record_idx].copy())
            hist.append((t, x.copy()))
            progress.report(t, stop, self.stats["steps"])
            if on_accept:
                on_accept(t, x)
            # step proposal
            p = 3 if len(hist) >= 3 and not order1 else 2
            grow = 2.0 if ratio == 0.0 else min(2.0, 0.9 * ratio ** (-1.0 / p))
            h = min(h * max(grow, 0.3), h_max)
            order1 = False
            # digital events and breakpoints
            if hit_bp:
                self.stats["breakpoints"] += 1
                self._touch = math.inf
                kernel.run_until(t)
                order1 = True
                hist = deque([(t, x.copy())], maxlen=3)
                h_next_bp = self._next_bp(t) - t
                h = min(h, opt.first_step * 1000, max(h_next_bp / 10.0, opt.first_step))
                h = max(h, opt.first_step)
            else:
                kernel.run_until(t)
        return np.array(times), np.array(rec)

    def _crossings(self, t0, t1, x0, x1):
        """Watch crossings inside the step, in time order, without applying them."""
        out = []
        for k, w in enumerate(self.watches):
            v0, v1 = w.value(x0), w.value(x1)
            new = None
            if w.state != 1 and v1 > w.high:
                new, thr = 1, w.high
            elif w.state != 0 and v1 < w.low:
                new, thr = 0, w.low
            if new is None:
                continue
            tc = t0 + (t1 - t0) * (thr - v0) / (v1 - v0) if v1 != v0 else t1
            out.append((min(max(tc, t0), t1), k, w, new))
        out.sort(key=lambda c: (c[0], c[1]))
        return out

    def _digital_in_step(self, t, t1, x, x1, coeffs):
        """Run the digital side through a solved analog step (t, x) -> (t1, x1).

        Digital events and watch crossings inside the step run in time order. One that only
        moves digital nets leaves the step alone, so a busy logic block costs the analog side
        nothing. One that changes an analog element (a driver stage command, ``notify``) at
        ``ts`` inside the step cuts it there: the digital side stops before any later event,
        and the caller re-solves the step to ``ts``. A block that reads an analog voltage
        inside the step gets the step solved to that instant (same integration formula), as
        exact as landing on it. Returns ``(t_end, x_end, touched_at_end)``: ``x_end`` is the
        solution at ``t_end`` when the step was cut (None when cut at ``t``) and
        ``touched_at_end`` says an analog change starts at ``t_end`` (a breakpoint there).
        """
        kernel = self.kernel
        eps = 1e-15 + 1e-12 * abs(t1)
        limit = t1
        solved: dict[float, np.ndarray] = {}
        idx = self.index

        def state_at(tq):
            if tq <= t + eps:
                return x
            if tq >= t1 - eps:
                return x1
            xq = solved.get(tq)
            if xq is None:
                a0, hterm, qh = coeffs(tq - t)
                xq = self._newton(tq, a0, self.C0 @ hterm, x, q_hist=qh)
                solved[tq] = xq
                self.stats["probe_solves"] += 1
            return xq

        def probe(net):
            if net in GROUND:
                return 0.0
            i = idx.get(net)
            return float(state_at(kernel.now)[i]) if i is not None else None

        def refine(tc, w, thr):
            """The crossing time from solves inside the step (regula falsi), not a straight
            line across it: a long step on a curved waveform would misplace it."""
            ta, va, tb, vb = t, w.value(x) - thr, t1, w.value(x1) - thr
            for _ in range(3):
                if not (t + eps < tc < t1 - eps) or tb - ta < 1e-3 * (t1 - t) + 1e-15:
                    break
                vc = w.value(state_at(tc)) - thr
                if vc == 0.0:
                    break
                if (vc > 0) == (va > 0):
                    ta, va = tc, vc
                else:
                    tb, vb = tc, vc
                tc = ta + (tb - ta) * (-va) / (vb - va) if vb != va else tc
            return tc

        saved_probe = kernel.probe
        kernel.probe = probe
        self._touch = math.inf
        pending = [(refine(tc, w, w.high if new else w.low), k, w, new)
                   for tc, k, w, new in self._crossings(t, t1, x, x1)]
        pending.sort(key=lambda c: (c[0], c[1]))
        try:
            while True:
                te = kernel.next_time()
                tc = pending[0][0] if pending else math.inf
                tn = min(te, tc)
                if tn > limit + eps:
                    break
                if tc <= te:
                    tc, _, w, new = pending.pop(0)
                    w.state = new
                    w.crossings.append((tc, new))
                    kernel.now = max(kernel.now, tc)
                    w.on_change(new, tc)
                else:
                    kernel.run_next()
                    self.stats["digital_events"] += 1
                if self._touch < limit:
                    limit = max(self._touch, t)
        finally:
            kernel.probe = saved_probe
        touched_end = self._touch <= limit + eps
        if limit >= t1 - eps:
            kernel.now = max(kernel.now, t1)
            return t1, x1, touched_end
        kernel.now = max(kernel.now, limit)
        if limit <= t + eps:
            return t, None, touched_end
        return limit, state_at(limit), touched_end

    def _check_watches(self, t0, t1, x0, x1):
        for w in self.watches:
            v0, v1 = w.value(x0), w.value(x1)
            new = None
            if w.state != 1 and v1 > w.high:
                new, thr = 1, w.high
            elif w.state != 0 and v1 < w.low:
                new, thr = 0, w.low
            if new is None:
                continue
            tc = t0 + (t1 - t0) * (thr - v0) / (v1 - v0) if v1 != v0 else t1
            tc = min(max(tc, t0), t1)
            w.state = new
            w.crossings.append((tc, new))
            saved = self.kernel.now
            self.kernel.now = tc
            w.on_change(new, tc)
            self.kernel.now = saved
