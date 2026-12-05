"""Circuit envelope (M6 stage B1, quasi-static): RF nets as complex envelopes on the timeline.

Decision: vault/Milestones/M6-rf/Decisions/RF - envelope.md.

The transient runs first, without the RF nets (``Circuit._partition``). Then, at each sample
time, every stateful RF block reads its controls from the transient (digital levels, analog
voltages) through a :class:`Probe` and sets its S-parameters; the RF network is solved at each
carrier (several carriers, e.g. one test tone per band, are solved one by one: the RF side is
linear, so each tone sees only the sources that carry it). The node voltage at time t is the phasor ``V(t)``; the RF signal is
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


def source_amp(src, t: float, fc: float) -> complex:
    """Open-circuit peak phasor of RF source ``src`` at time ``t`` on carrier ``fc``. An
    ``amp`` callable with ``per_tone = True`` takes ``(t, fc)``: a source whose tones differ in
    level (a clock's harmonics); otherwise every tone of the source has ``amp(t)``."""
    if getattr(src.amp, "per_tone", False):
        return complex(src.amp(t, fc))
    return complex(src.amp(t))


def settle_limits(elements, x_op, tries: int = 200):
    """Let junction-limited elements (diodes) reach ``x_op`` before they are linearised there:
    their voltage step limiting otherwise linearises them part of the way."""
    f = np.zeros(x_op.size)
    for e in elements:
        for _ in range(tries):
            e.stamp_nl(x_op, Acc(), f)
            if not getattr(e, "limited", False):
                break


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
        self.carriers = sorted({float(f) for e in self.sources for f in e.f})
        self.fc = self.carriers[0] if self.carriers else None
        self.blocks = _stateful(circuit)
        self._x_op = np.zeros(self.engine.n)
        # nonlinear elements on the RF side (a diode on a biased RF net): linearised at the
        # transient's operating point at each sample, which joins the state key (to 1 mV)
        self._nl = [e for e in self.engine.el if e.nonlinear or e.has_charge]
        self._op_nodes = sorted({n for e in self._nl for n in e.nodes
                                 if n not in E.GROUND and n in self.index})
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
        """Set every stateful block from the transient at time ``t``, and the operating point
        the RF side's nonlinear elements are linearised at; returns the state key."""
        probe = Probe(self.res, t)
        key = tuple(b.rf_update(t, probe) for b in self.blocks)
        if self._op_nodes:
            op = tuple(round(probe.v(n), 3) if n in self.res._col else 0.0
                       for n in self._op_nodes)
            if op != getattr(self, "_op", None):
                self._op = op
                for n, v in zip(self._op_nodes, op, strict=True):
                    self._x_op[self.index[n]] = v
                settle_limits(self._nl, self._x_op)
            key = (*key, op)
        return key

    def _unit_solution(self, key):
        """Per carrier, the node response to a unit drive at each source (zero for a source
        without that carrier): array (n_carriers, n, n_sources)."""
        x = self._cache.get(key)
        if x is None:
            x = np.zeros((len(self.carriers), self.engine.n, len(self.sources)), dtype=complex)
            for c, fc in enumerate(self.carriers):
                rhs = np.zeros((self.engine.n, len(self.sources)), dtype=complex)
                for k, s in enumerate(self.sources):
                    if fc not in s.f:
                        continue
                    p, n = s.ix
                    if p >= 0:
                        rhs[p, k] += 1.0 / s.z0
                    if n >= 0:
                        rhs[n, k] -= 1.0 / s.z0
                x[c] = self.engine.ac([fc], rhs, x_op=self._x_op)[0][0]
            self._cache[key] = x
        return x

    def _solve(self, n_points):
        self.t = self._times(n_points)
        n_nodes = self.engine.n_nodes
        self.xc = np.zeros((len(self.carriers), self.t.size, n_nodes), dtype=complex)
        self.amps_c = np.zeros((len(self.carriers), self.t.size, len(self.sources)),
                               dtype=complex)
        self.keys = []
        if self.fc is None:
            self.x = np.zeros((self.t.size, n_nodes), dtype=complex)
            return
        for i, t in enumerate(self.t):
            key = self.set_state(float(t))
            self.keys.append(key)
            unit = self._unit_solution(key)
            for c, fc in enumerate(self.carriers):
                a = np.array([source_amp(s, float(t), fc) for s in self.sources])
                self.amps_c[c, i] = a
                self.xc[c, i, :] = unit[c, :n_nodes, :] @ a
        self.x = self.xc[0]  # the first (lowest) carrier, for single-carrier use
        self.n_states = len(self._cache)

    def _carrier(self, f):
        if f is None:
            if len(self.carriers) > 1:
                raise ValueError(f"carriers {self.carriers} Hz: pass f= to pick one")
            return 0
        k = int(np.argmin(np.abs(np.asarray(self.carriers) - float(f))))
        if abs(self.carriers[k] - float(f)) > 1e-9 * max(abs(float(f)), 1.0):
            raise KeyError(f"no carrier at {f:g} Hz (carriers {self.carriers})")
        return k

    def leakage(self, states: dict, signals: dict, out_port: int = 1, in_port: int = 0,
                ports=None, z0=50.0, unknown_tol_db: float = 0.5) -> Leakage:
        """Transmission |S[out_port, in_port]| (dB) with the block states at each time of
        ``states`` ({name: t}) at each frequency of ``signals`` ({name: Hz}): which signals a
        switched path passes and which it rejects. Ports as in :meth:`snapshot` (0-based
        indices). Entries that depend on S-parameter data past its measured range by more than
        ``unknown_tol_db`` are unknown (see ``Circuit.sparams``)."""
        names, freqs = list(signals), np.array([float(signals[k]) for k in signals])
        order = np.argsort(freqs)
        mdb = np.zeros((len(states), len(names)))
        unk = np.zeros((len(states), len(names)), dtype=bool)
        for a, t in enumerate(states.values()):
            net = self.snapshot(float(t), freqs[order], ports, z0, unknown_tol_db)
            x = net.s[:, out_port, in_port]
            mdb[a, order] = 20.0 * np.log10(np.maximum(np.abs(x), 1e-30))
            unk[a, order] = net.unknown[:, out_port, in_port]
        return Leakage(states, names, mdb, unk)

    def dynamic(self, dt: float, stop: float | None = None, fit_bw: float | None = None,
                tol: float = 1e-4) -> Envelope:
        """The same RF network with envelope dynamics (stage B3): integrated in time at step
        ``dt`` instead of re-solved at each sample, so filters ring and lines delay. Returns
        an envelope with the same methods, sampled every ``dt``; ``fits`` lists each
        element's rational model and its fit error per carrier. See :mod:`quirket.rf.dynamic`."""
        from quirket.rf.dynamic import integrate

        out = object.__new__(type(self))
        out.__dict__.update(self.__dict__)
        out.t, out.xc, out.amps_c, out.keys, out.fits = integrate(self, dt, stop, fit_bw, tol)
        out.x = out.xc[0] if len(out.carriers) else np.zeros((out.t.size, self.engine.n_nodes))
        out.dt = float(dt)
        return out

    def fit_report(self) -> list[dict]:
        """Per carrier and element: poles used and the worst fit error (dynamic envelopes)."""
        rows = []
        for fc, f in zip(self.carriers, getattr(self, "fits", []), strict=False):
            for m in f["models"]:
                rows.append({"carrier_hz": fc, "element": m.element.name,
                             "poles": int(m.poles.size), "fit_error": m.err,
                             "fit_bw_hz": f["fit_bw_hz"]})
        return rows

    # results ---------------------------------------------------------------------------------
    def phasor(self, net: str, f=None):
        """Complex envelope (peak phasor, volts) of ``net`` at the sample times, at carrier
        ``f`` (Hz; may be left out when there is one carrier)."""
        k = self._carrier(f)
        if net in E.GROUND:
            return np.zeros(self.t.size, dtype=complex)
        if net not in self.index:
            raise KeyError(f"{net!r} is not an RF net")
        return self.xc[k, :, self.index[net]]

    def v(self, net: str, f=None) -> Waveform:
        """Envelope magnitude |V| (peak volts) of ``net``."""
        return Waveform(self.t, np.abs(self.phasor(net, f)), f"|{net}|")

    def phase(self, net: str, f=None) -> Waveform:
        """Envelope phase of ``net`` (degrees, unwrapped)."""
        return Waveform(self.t, np.degrees(np.unwrap(np.angle(self.phasor(net, f)))),
                        f"arg {net}")

    def dbm(self, net: str, z: float = 50.0, f=None) -> Waveform:
        """Power that the envelope of ``net`` delivers into ``z`` ohms, |V|^2 / (2 z), in dBm."""
        p = np.abs(self.phasor(net, f)) ** 2 / (2.0 * z)
        return Waveform(self.t, 10.0 * np.log10(np.maximum(p, 1e-30) / 1e-3), f"P({net})")

    @property
    def amps(self):
        """Source phasors (t, sources), each source on its own first tone."""
        if not self.carriers:
            return np.zeros((self.t.size, len(self.sources)), dtype=complex)
        cols = [self.amps_c[self.carriers.index(float(s.f[0])), :, k]
                for k, s in enumerate(self.sources)]
        return np.stack(cols, axis=1) if cols else np.zeros((self.t.size, 0), dtype=complex)

    def available_dbm(self, source: str, f=None) -> Waveform:
        """Available power of an RF source block (dBm) over the sample times, on carrier ``f``
        (default: the source's first tone)."""
        k = [s.block for s in self.sources].index(source)
        z = self.sources[k].z0
        a = self.amps[:, k] if f is None else self.amps_c[self._carrier(f), :, k]
        p = np.abs(a) ** 2 / (8.0 * z)
        return Waveform(self.t, 10.0 * np.log10(np.maximum(p, 1e-30) / 1e-3), f"Pavs({source})")

    def gain_db(self, net: str, source: str, z: float = 50.0, f=None) -> Waveform:
        """Transducer gain from ``source`` (available power) to the power into ``z`` at ``net``."""
        g = self.dbm(net, z, f).y - self.available_dbm(source, f).y
        return Waveform(self.t, g, f"G({source}->{net})")

    def demodulate(self, net: str, t):
        """The RF waveform sum_k Re{V_k(t) e^(j w_k t)} at times ``t`` over every carrier
        (envelopes interpolated)."""
        t = np.asarray(t, dtype=float)
        out = np.zeros(t.shape)
        for fc in self.carriers:
            ph = self.phasor(net, fc)
            env = np.interp(t, self.t, ph.real) + 1j * np.interp(t, self.t, ph.imag)
            out += np.real(env * np.exp(2j * math.pi * fc * t))
        return out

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

    def data_range(self) -> tuple[float, float]:
        """Frequencies where every S-parameter data set of the RF network has data: fixed
        S-parameter blocks and the per-state networks of state-set blocks (an SPnT's
        ``states``). (0, inf) when there is none."""
        from quirket.core.elements import SParamElement

        nets = [e.net for e in self.engine.el
                if type(e) is SParamElement and getattr(e, "net", None) is not None]
        for blk in self.blocks:
            states = getattr(blk, "states", None)
            if isinstance(states, dict):
                nets += [v for v in states.values() if isinstance(v, Network)]
        nets = [x for x in nets if len(x.f)]
        if not nets:
            return 0.0, math.inf
        return max(float(x.f[0]) for x in nets), min(float(x.f[-1]) for x in nets)

    def default_freqs(self, n=241):
        """Snapshot grid: 0.25 to 1.75 times a single carrier, else 0.5 x lowest to 1.5 x
        highest carrier; kept inside :meth:`data_range` (S-parameter files are not
        extrapolated, so a wider grid could not be evaluated)."""
        if not self.carriers:
            return np.zeros(0)
        if len(self.carriers) == 1:
            lo, hi = 0.25 * self.fc, 1.75 * self.fc
        else:
            lo, hi, n = 0.5 * self.carriers[0], 1.5 * self.carriers[-1], max(n, 401)
        d_lo, d_hi = self.data_range()
        lo, hi = max(lo, d_lo), min(hi, d_hi)
        if not lo < hi:
            raise ValueError(f"no frequencies around the carriers {self.carriers} Hz lie inside "
                             f"the S-parameter data ({d_lo:g} to {d_hi:g} Hz)")
        return np.linspace(lo, hi, n)

    def snapshot(self, t: float, freqs, ports=None, z0=50.0, unknown_tol_db=None) -> Network:
        """S-parameters of the RF network with the block states at time ``t``.

        ``ports`` None: the RF source and load blocks, in netlist order, each at its own z0
        (their own terminations are lifted). Otherwise nets or (p, n) pairs, terminated in
        ``z0`` on top of whatever is connected there.

        ``unknown_tol_db``: see :func:`quirket.rf.analysis.sparams` (``Network.unknown``).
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
            net = _sparams(self.engine, self.index, freqs, pairs, zr, self._x_op, unknown_tol_db)
        finally:
            for e in lifted:
                e.active = True
        net.name = f"{self.circuit.name}[{','.join(names)}] @ {t:g} s"
        return net


class Leakage:
    """|S| from one port to another for each RF state (rows) at each test frequency (columns),
    in dB. ``db`` is NaN where the value depends on S-parameter data outside its measured range
    (``unknown``); ``model_db`` keeps the value the extended data gives there."""

    def __init__(self, states, signals, model_db, unknown):
        self.states, self.signals = list(states), list(signals)
        self.model_db = np.asarray(model_db, dtype=float)
        self.unknown = np.asarray(unknown, dtype=bool)
        self.db = np.where(self.unknown, np.nan, self.model_db)

    def to_dict(self) -> dict:
        return {st: {sg: (None if self.unknown[a, b] else float(self.model_db[a, b]))
                     for b, sg in enumerate(self.signals)} for a, st in enumerate(self.states)}

    def table(self) -> str:
        w = max(10, *(len(x) for x in self.signals))
        lines = [" " * 12 + "".join(f"{sg:>{w + 1}s}" for sg in self.signals)]
        for a, st in enumerate(self.states):
            cells = ["unknown" if self.unknown[a, b] else f"{self.model_db[a, b]:+.1f} dB"
                     for b in range(len(self.signals))]
            lines.append(f"{st[:12]:12s}" + "".join(f"{c:>{w + 1}s}" for c in cells))
        return "\n".join(lines)


def _sparams(engine, index, freqs, pairs, zr, x_op, unknown_tol_db=None) -> Network:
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
    net = Network(freqs, s, zr)
    if unknown_tol_db is not None:
        net.unknown = _unknown(engine, index, freqs, pairs, zr, x_op, s, float(unknown_tol_db))
    return net


def _alternatives(n):
    """S that an unmeasured N-port could have, far apart: matched absorber, open, short, and
    for a two-port a matched thru."""
    alts = [np.zeros((n, n), complex), np.eye(n, dtype=complex), -np.eye(n, dtype=complex)]
    if n == 2:
        alts.append(np.array([[0, 1], [1, 0]], dtype=complex))
    return alts


def _unknown(engine, index, freqs, pairs, zr, x_op, s, tol_db):
    """True where some S-parameter block is used outside its data range and replacing its S
    there by any of :func:`_alternatives` moves the entry by more than ``tol_db`` (magnitude
    and vector: |S' - S| > (10^(tol/20) - 1) |S|)."""
    mask = np.zeros(s.shape, dtype=bool)
    lim = 10.0 ** (tol_db / 20.0) - 1.0
    for e in engine.el:
        if not isinstance(e, E.SParamElement):
            continue
        out = ~e.net.in_data(freqs)
        if not out.any():
            continue
        for alt in _alternatives(e.net.n_ports):
            e.s_override = alt
            try:
                s2 = _sparams(engine, index, freqs[out], pairs, zr, x_op).s
            finally:
                e.s_override = None
            mask[out] |= np.abs(s2 - s[out]) > lim * np.abs(s[out]) + 1e-15
    return mask


def solve_envelope(circuit, res, elements, n_points=401) -> Envelope:
    return Envelope(circuit, res, elements, n_points)
