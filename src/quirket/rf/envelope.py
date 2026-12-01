"""Circuit envelope (M6 stage B1, quasi-static): RF nets as complex envelopes on the timeline.

Decision: vault/Milestones/M6-rf/Decisions/RF - envelope.md.

The transient runs first, without the RF nets (``Circuit._partition``). Then, at each sample
time, every stateful RF block reads its controls from the transient (digital levels, analog
voltages) through a :class:`Probe` and sets its S-parameters; the RF network is solved at the
carrier. The node voltage at time t is the phasor ``V(t)``; the RF signal is
``Re{V(t) exp(j 2 pi f_c t)}``. Quasi-static: the RF network is taken to settle instantly, so
envelope changes faster than about 1 / (group delay) are not resolved (stage B3).

Linearity makes this cheap: per distinct set of block states one solve gives the response to a
unit drive at every source, and each sample is that solution times the source amplitudes.
"""

from __future__ import annotations

import math

import numpy as np

from quirket.core import elements as E
from quirket.core.digital import Kernel
from quirket.core.elements import Acc
from quirket.core.engine import Engine, Options
from quirket.core.waveform import Waveform
from quirket.rf.network import Network, _as_z0


class Probe:
    """What an RF block may read from the transient at one time: ``v(net)`` and ``d(net)``."""

    def __init__(self, res, t: float = 0.0):
        self.res, self.t = res, t
        self._w = {}

    def v(self, net: str, t: float | None = None) -> float:
        if net in E.GROUND:
            return 0.0
        w = self._w.get(net)
        if w is None:
            w = self._w[net] = self.res.v(net)
        return float(w.at(self.t if t is None else t))

    def wave(self, net: str):
        self.v(net)
        return self._w.get(net)

    def d(self, net: str, t: float | None = None):
        return self.res.d(net).at(self.t if t is None else t)

    def events(self, net: str):
        """[(t, level)] of a digital net over the run."""
        return list(self.res.d(net).events)


def _stateful(circuit):
    return [b for b in circuit.blocks.values() if hasattr(b, "rf_update")]


class Envelope:
    """Complex envelopes of the RF nets over time (``Result.rf``)."""

    def __init__(self, circuit, res, elements, n_points=401):
        self.circuit, self.res = circuit, res
        self.elements = elements
        nodes = circuit.nodes(elements)
        self.index = {n: i for i, n in enumerate(nodes)}
        self.engine = Engine(elements, nodes, Kernel(), [], Options(gmin=1e-12))
        self.sources = [e for e in elements if isinstance(e, E.RFPort) and e.f is not None]
        self.ports = [e for e in elements if isinstance(e, E.RFPort)]
        carriers = sorted({float(e.f) for e in self.sources})
        if len(carriers) > 1:
            raise ValueError(f"RF sources at {carriers} Hz: one carrier per circuit for now")
        self.fc = carriers[0] if carriers else None
        self.blocks = _stateful(circuit)
        self._x_op = np.zeros(self.engine.n)
        self._cache: dict = {}
        self._solve(n_points)

    # sampling --------------------------------------------------------------------------------
    def _times(self, n_points):
        stop = float(self.res.stop)
        t = set(np.linspace(0.0, stop, max(int(n_points), 2)).tolist())
        probe = Probe(self.res)
        for b in self.blocks:
            t.update(getattr(b, "rf_times", lambda p: [])(probe))
        for s in self.sources:
            t.update(getattr(s.amp, "corners", list)())
        arr = np.array(sorted(x for x in t if 0.0 <= x <= stop))
        keep = np.concatenate(([True], np.diff(arr) > 1e-15 * max(stop, 1e-30)))
        return arr[keep]

    def set_state(self, t: float):
        """Set every stateful block from the transient at time ``t``; returns the state key."""
        probe = Probe(self.res, t)
        return tuple(b.rf_update(t, probe) for b in self.blocks)

    def _unit_solution(self, key):
        x = self._cache.get(key)
        if x is None:
            rhs = np.zeros((self.engine.n, len(self.sources)), dtype=complex)
            for k, s in enumerate(self.sources):
                p, n = s.ix
                if p >= 0:
                    rhs[p, k] += 1.0 / s.z0
                if n >= 0:
                    rhs[n, k] -= 1.0 / s.z0
            x = self.engine.ac([self.fc], rhs, x_op=self._x_op)[0][0]
            self._cache[key] = x
        return x

    def _solve(self, n_points):
        self.t = self._times(n_points)
        n_nodes = self.engine.n_nodes
        self.x = np.zeros((self.t.size, n_nodes), dtype=complex)
        self.amps = np.zeros((self.t.size, len(self.sources)), dtype=complex)
        self.keys = []
        if self.fc is None:
            return
        for i, t in enumerate(self.t):
            key = self.set_state(float(t))
            self.keys.append(key)
            a = np.array([complex(s.amp(float(t))) for s in self.sources])
            self.amps[i] = a
            self.x[i] = self._unit_solution(key)[:n_nodes] @ a
        self.n_states = len(self._cache)

    # results ---------------------------------------------------------------------------------
    def phasor(self, net: str):
        """Complex envelope (peak phasor, volts) of ``net`` at the sample times."""
        if net in E.GROUND:
            return np.zeros(self.t.size, dtype=complex)
        if net not in self.index:
            raise KeyError(f"{net!r} is not an RF net")
        return self.x[:, self.index[net]]

    def v(self, net: str) -> Waveform:
        """Envelope magnitude |V| (peak volts) of ``net``."""
        return Waveform(self.t, np.abs(self.phasor(net)), f"|{net}|")

    def phase(self, net: str) -> Waveform:
        """Envelope phase of ``net`` (degrees, unwrapped)."""
        return Waveform(self.t, np.degrees(np.unwrap(np.angle(self.phasor(net)))), f"arg {net}")

    def dbm(self, net: str, z: float = 50.0) -> Waveform:
        """Power that the envelope of ``net`` delivers into ``z`` ohms, |V|^2 / (2 z), in dBm."""
        p = np.abs(self.phasor(net)) ** 2 / (2.0 * z)
        return Waveform(self.t, 10.0 * np.log10(np.maximum(p, 1e-30) / 1e-3), f"P({net})")

    def available_dbm(self, source: str) -> Waveform:
        """Available power of an RF source block (dBm) over the sample times."""
        k = [s.block for s in self.sources].index(source)
        z = self.sources[k].z0
        p = np.abs(self.amps[:, k]) ** 2 / (8.0 * z)
        return Waveform(self.t, 10.0 * np.log10(np.maximum(p, 1e-30) / 1e-3), f"Pavs({source})")

    def gain_db(self, net: str, source: str, z: float = 50.0) -> Waveform:
        """Transducer gain from ``source`` (available power) to the power into ``z`` at ``net``."""
        g = self.dbm(net, z).y - self.available_dbm(source).y
        return Waveform(self.t, g, f"G({source}->{net})")

    def demodulate(self, net: str, t):
        """The RF waveform Re{V(t) e^(j w_c t)} at times ``t`` (envelope interpolated)."""
        t = np.asarray(t, dtype=float)
        ph = self.phasor(net)
        env = np.interp(t, self.t, ph.real) + 1j * np.interp(t, self.t, ph.imag)
        return np.real(env * np.exp(2j * math.pi * self.fc * t))

    def states(self):
        """Distinct RF states in order of first use: (state index per sample, first time of each)."""
        order, idx = {}, np.zeros(self.t.size, dtype=np.int32)
        first = []
        for i, key in enumerate(self.keys):
            if key not in order:
                order[key] = len(order)
                first.append(float(self.t[i]))
            idx[i] = order[key]
        return idx, first

    def default_freqs(self, n=241):
        return np.linspace(0.25 * self.fc, 1.75 * self.fc, n) if self.fc else np.zeros(0)

    def snapshot(self, t: float, freqs, ports=None, z0=50.0) -> Network:
        """S-parameters of the RF network with the block states at time ``t``.

        ``ports`` None: the RF source and load blocks, in netlist order, each at its own z0
        (their own terminations are lifted). Otherwise nets or (p, n) pairs, terminated in
        ``z0`` on top of whatever is connected there.
        """
        freqs = np.atleast_1d(np.asarray(freqs, dtype=float))
        self.set_state(float(t))
        lifted = []
        if ports is None:
            pairs = [(e.nodes[0], e.nodes[1]) for e in self.ports]
            zr = np.array([e.z0 for e in self.ports])
            names = [e.block for e in self.ports]
            for e in self.ports:
                e.active = False
                lifted.append(e)
        else:
            pairs = [(p, "GND") if isinstance(p, str) else (str(p[0]), str(p[1])) for p in ports]
            zr = _as_z0(z0, len(pairs))
            names = [p for p, _ in pairs]
        try:
            net = _sparams(self.engine, self.index, freqs, pairs, zr, self._x_op)
        finally:
            for e in lifted:
                e.active = True
        net.name = f"{self.circuit.name}[{','.join(names)}] @ {t:g} s"
        return net


def _sparams(engine, index, freqs, pairs, zr, x_op) -> Network:
    def ix(n):
        if n in E.GROUND:
            return -1
        if n not in index:
            raise KeyError(f"{n!r} is not an RF net")
        return index[n]

    n = len(pairs)
    ixs = [(ix(p), ix(q)) for p, q in pairs]
    term = Acc()
    rhs = np.zeros((engine.n, n), dtype=complex)
    for j, ((ip, iq), z) in enumerate(zip(ixs, zr)):
        term.conductance(ip, iq, 1.0 / z)
        if ip >= 0:
            rhs[ip, j] += 1.0 / z
        if iq >= 0:
            rhs[iq, j] -= 1.0 / z
    x, _ = engine.ac(freqs, rhs, extra=term, x_op=x_op)
    v = np.zeros((freqs.size, n, n), dtype=complex)
    for k, (ip, iq) in enumerate(ixs):
        v[:, k, :] = (x[:, ip, :] if ip >= 0 else 0.0) - (x[:, iq, :] if iq >= 0 else 0.0)
    s = 2.0 * v * np.sqrt(zr[None, None, :] / zr[None, :, None]) - np.eye(n)[None]
    return Network(freqs, s, zr)


def solve_envelope(circuit, res, elements, n_points=401) -> Envelope:
    return Envelope(circuit, res, elements, n_points)
