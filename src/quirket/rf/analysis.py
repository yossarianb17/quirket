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
from quirket.core.elements import Acc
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


def sparams(circuit, freqs, ports, z0=50.0, gmin=1e-12) -> Network:
    freqs = np.atleast_1d(np.asarray(freqs, dtype=float))
    engine, index, x_op = _engine(circuit, gmin)
    pairs = [_pair(p) for p in ports]
    n = len(pairs)
    zr = _as_z0(z0, n)
    ixs = [(_ix(index, p), _ix(index, q)) for p, q in pairs]
    term = Acc()
    rhs = np.zeros((engine.n, n), dtype=complex)
    for j, ((ip, iq), z) in enumerate(zip(ixs, zr)):
        term.conductance(ip, iq, 1.0 / z)
        if ip >= 0:
            rhs[ip, j] += 1.0 / z  # Norton form of a 1 V source behind z0
        if iq >= 0:
            rhs[iq, j] -= 1.0 / z
    x, _ = engine.ac(freqs, rhs, extra=term, x_op=x_op)
    v = np.zeros((freqs.size, n, n), dtype=complex)
    for k, (ip, iq) in enumerate(ixs):
        v[:, k, :] = (x[:, ip, :] if ip >= 0 else 0.0) - (x[:, iq, :] if iq >= 0 else 0.0)
    s = 2.0 * v * np.sqrt(zr[None, None, :] / zr[None, :, None]) - np.eye(n)[None]
    names = ",".join(p for p, _ in pairs)
    return Network(freqs, s, zr, name=f"{circuit.name}[{names}]")
