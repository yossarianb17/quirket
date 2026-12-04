"""AC small-signal and S-parameter analysis of a Circuit.

Decision: vault/Milestones/M6-rf/Decisions/RF - AC and S-parameter analysis.md.

The circuit is linearised at its DC operating point (digital side settled at t = 0, drivers at
their initial state, diodes at their bias). Each port is terminated in its reference impedance and
driven in turn by a Norton source (1 V behind z0); with ``V_k`` the port voltages,
``S_kj = 2 V_k / V_s * sqrt(z0_j / z0_k) - delta_kj``. One factorisation per frequency serves all
ports.
"""

from __future__ import annotations

import numpy as np

from quirket.core import elements as E
from quirket.core.engine import Options
from quirket.rf.network import Network, _as_z0


class ACResult:
    """Complex small-signal node voltages over frequency."""

    def __init__(self, f, x, index, x_op):
        self.f, self._x, self._index, self.x_op = f, x, index, x_op

    def v(self, net, ref=None):
        def one(n):
            if n in E.GROUND:
                return np.zeros(self.f.size, dtype=complex)
            return self._x[:, self._index[n]]

        return one(net) - (one(ref) if ref is not None else 0.0)

    def op(self, net) -> float:
        """DC operating-point voltage of ``net``."""
        return 0.0 if net in E.GROUND else float(self.x_op[self._index[net]])


def _pair(p):
    if isinstance(p, (tuple, list)):
        return str(p[0]), str(p[1])
    return str(p), "GND"


def _ix(index, net):
    if net in E.GROUND:
        return -1
    if net not in index:
        raise ValueError(f"net {net!r} is not in the circuit")
    return index[net]


def _engine(circuit, gmin):
    """Engine with node leak ``gmin`` for AC; the operating point always uses at least 1e-12 S
    so nodes that only the port terminations tie down still have a DC solution."""
    engine, _k, _w, _names, index = circuit._setup(Options(gmin=max(gmin, 1e-12)))
    x_op = engine.operating_point()
    if gmin < 1e-12:
        engine._set_gmin(gmin)
    return engine, index, x_op


def ac(circuit, freqs, inject, gmin=1e-12) -> ACResult:
    freqs = np.atleast_1d(np.asarray(freqs, dtype=float))
    engine, index, x_op = _engine(circuit, gmin)
    rhs = np.zeros((engine.n, 1), dtype=complex)
    for key, amp in inject.items():
        p, n = _pair(key)
        ip, in_ = _ix(index, p), _ix(index, n)
        if ip >= 0:
            rhs[ip, 0] += amp
        if in_ >= 0:
            rhs[in_, 0] -= amp
    x, _ = engine.ac(freqs, rhs, x_op=x_op)
    return ACResult(freqs, x[:, :, 0], index, x_op)


def _engine_at(circuit, at, result):
    """The last run's engine, linearised at time ``at`` from the run's solution there."""
    engine = getattr(circuit, "engine", None)
    if engine is None or result is None:
        raise ValueError("at = ... needs a run of this circuit and its result")
    if getattr(circuit, "_rf_elements", None):
        raise ValueError("at = ... needs a run without RF nets (their elements are solved apart)")
    index = engine.index
    x0 = np.zeros(engine.n)
    for net, i in index.items():
        if net in result._col:
            w = result.v(net)
            x0[i] = float(np.interp(at, w.t, w.y))
    return engine, index, engine.linearise_at(float(at), x0)


def sparams(circuit, freqs, ports, z0=50.0, gmin=1e-12, unknown_tol_db=None, at=None,
            result=None) -> Network:
    from quirket.rf.envelope import _sparams

    freqs = np.atleast_1d(np.asarray(freqs, dtype=float))
    if at is not None:
        engine, index, x_op = _engine_at(circuit, at, result)
    else:
        engine, index, x_op = _engine(circuit, gmin)
    pairs = [_pair(p) for p in ports]
    for p, q in pairs:
        _ix(index, p), _ix(index, q)
    # A measurement port takes the place of an RF source or load on the same net (as a VNA
    # cable replaces the generator at that connector); RF terminations elsewhere stay.
    from quirket.core import elements as E

    def key(a, b):
        g = {"GND" if x in E.GROUND else x for x in (a, b)}
        return frozenset(g)

    at_ports = {key(p, q) for p, q in pairs}
    replaced = [e for e in engine.el if isinstance(e, E.RFPort) and e.active
                and key(*e.nodes) in at_ports]
    for e in replaced:
        e.active = False
    try:
        net = _sparams(engine, index, freqs, pairs, _as_z0(z0, len(pairs)), x_op, unknown_tol_db)
    finally:
        for e in replaced:
            e.active = True
    net.name = f"{circuit.name}[{','.join(p for p, _ in pairs)}]"
    return net
