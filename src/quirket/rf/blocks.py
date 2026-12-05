"""RF blocks: S-parameter N-ports, lines, sources and loads, switches and amplifiers.

Pin API sketch section 7: an RF port is a pin with a reference impedance on the same nets as
everything else. Their pins are ``RF`` pins: in AC and S-parameter analysis they are ordinary
nets; in transient they carry a complex envelope at the carrier (:mod:`quirket.rf.envelope`).
Blocks with an ``rf_update(t, probe)`` method change their S-parameters with their controls.
"""

from __future__ import annotations

import bisect
import functools
import math
from pathlib import Path

import numpy as np

from quirket.core import elements as E
from quirket.core.block import RF, Analog, Block, Digital, Param
from quirket.rf import touchstone
from quirket.rf.lines import RLGC, Microstrip
from quirket.rf.network import Network


class SParams(Block):
    """N-port from a Touchstone file or a :class:`Network`.

    ``SParams("LNA1", "amp.s2p", port1="RF_IN", port2="RF_OUT")``. Ports are referenced to
    ``ref`` (GND by default); pass ``ref1=...`` etc. for a port with its own return net.
    """

    category = "filter"

    def __init__(self, name, data, ref="GND", **ports):
        net = data if isinstance(data, Network) else touchstone.read(Path(data))
        self.network = net
        n = net.n_ports
        if type(self) is SParams:
            attrs = {}
            for k in range(1, n + 1):
                attrs[f"port{k}"] = RF(number=str(2 * k - 1))
                attrs[f"ref{k}"] = RF(number=str(2 * k))
            self.__class__ = type(f"SParams{n}", (SParams,), attrs)
        kw = {f"ref{k}": ref for k in range(1, n + 1)}
        kw.update(ports)
        super().__init__(name, **kw)
        missing = [f"port{k}" for k in range(1, n + 1) if f"port{k}" not in self._nets]
        if missing:
            raise TypeError(f"{name}: {', '.join(missing)} not wired")

    def build(self, b):
        nets = []
        for k in range(1, self.network.n_ports + 1):
            nets += [self._nets[f"port{k}"], self._nets[f"ref{k}"]]
        b._add(E.SParamElement(self.name, nets, self.network))


class _Line(Block):

    category = "line"
    p1 = RF(number="1")
    n1 = RF(number="2")
    p2 = RF(number="3")
    n2 = RF(number="4")
    length = Param(0.01, "m", "physical length")

    def model(self):
        raise NotImplementedError

    def build(self, b):
        b._add(E.ACLine(self.name, self.p1.net, self.n1.net, self.p2.net, self.n2.net,
                        self.model(), self.length))


class LossyLine(_Line):
    """RLGC line (per-metre constants, optional skin effect and loss tangent). """

    r = Param(0.0, "ohm/m", "series resistance")
    l = Param(250e-9, "H/m", "series inductance")
    g = Param(0.0, "S/m", "shunt conductance")
    c = Param(100e-12, "F/m", "shunt capacitance")
    r_skin = Param(0.0, "ohm/m/sqrt(Hz)", "skin-effect resistance coefficient")
    tan_d = Param(0.0, "", "dielectric loss tangent")

    def model(self):
        return RLGC(self.r, self.l, self.g, self.c, self.r_skin, self.tan_d)


class MicrostripLine(_Line):
    """Microstrip (Hammerstad-Jensen, Kirschning-Jansen dispersion, conductor and dielectric
    loss).  ``n1``/``n2`` are the ground plane under each end."""

    w = Param(1e-3, "m", "strip width")
    h = Param(0.5e-3, "m", "substrate height")
    er = Param(4.3, "", "substrate relative permittivity")
    t = Param(35e-6, "m", "copper thickness")
    tan_d = Param(0.0, "", "substrate loss tangent")
    rho = Param(1.72e-8, "ohm m", "conductor resistivity")
    rough = Param(0.0, "m", "RMS conductor roughness")

    def model(self):
        return Microstrip(self.w, self.h, self.er, self.t, self.tan_d, self.rho, self.rough)


# sources and loads ---------------------------------------------------------------------------
class _Amplitude:
    """Source phasor over time from (t, dBm) points: sqrt(power) is linear between points."""

    def __init__(self, p_dbm, z0, phase_deg):
        pts = p_dbm if isinstance(p_dbm, (list, tuple)) else [(0.0, p_dbm)]
        pts = sorted((float(t), -np.inf if p is None else float(p)) for t, p in pts)
        self.t = [t for t, _ in pts]
        # peak open-circuit volts: P_avail = |Vs|^2 / (8 z0)
        self.a = [math.sqrt(8.0 * z0 * 1e-3 * 10 ** (p / 10.0)) if np.isfinite(p) else 0.0
                  for _, p in pts]
        self.rot = complex(np.exp(1j * np.radians(phase_deg)))

    def __call__(self, t):
        return float(np.interp(t, self.t, self.a)) * self.rot

    def corners(self):
        return list(self.t)


class RFSource(Block):
    """RF generator: carrier ``f``, available power ``p_dbm`` behind ``z0``.

    ``f`` may be a list of carriers (test tones): each gets ``p_dbm`` and is solved on its own
    (the RF side is linear). ``p_dbm`` is a number or a list of ``(t, dBm)`` points (None or -inf
    for off); the envelope amplitude (sqrt of power) is linear between points. In AC /
    S-parameter analysis the source is its ``z0`` termination.
    """

    category = "source"

    out = RF(number="1")
    ref = RF(number="2")
    f = Param(1e9, "Hz", "carrier frequency, or a list of carriers")
    p_dbm = Param(-20.0, "dBm", "available power, or [(t, dBm), ...]")
    z0 = Param(50.0, "ohm", "source impedance")
    phase = Param(0.0, "deg", "carrier phase")

    def __init__(self, name, ref="GND", **kw):
        super().__init__(name, ref=ref, **kw)

    def build(self, b):
        tones = tuple(float(x) for x in np.atleast_1d(self.f))
        b._add(E.RFPort(self.name, [self.out.net, self.ref.net], self.z0, tones,
                        _Amplitude(self.p_dbm, self.z0, self.phase)))


class RFLoad(Block):
    """Matched load (``z0``) on an RF net: a power meter in the envelope, a port in snapshots."""

    category = "load"

    inp = RF(number="1")
    ref = RF(number="2")
    z0 = Param(50.0, "ohm", "load resistance")

    def __init__(self, name, ref="GND", **kw):
        super().__init__(name, ref=ref, **kw)

    def build(self, b):
        b._add(E.RFPort(self.name, [self.inp.net, self.ref.net], self.z0))


# switches -------------------------------------------------------------------------------------
def throw_matrix(n_throws, on, il_db, iso_db, rl_db, absorptive=True, phase_deg=0.0):
    """(n+1)-port S of an SPnT (port 0 the common) with throw ``on`` (1..n, 0 for all off).

    Passive by construction. The on path's reflections are in quadrature with its transmission
    (as in a symmetric two-port), so |t|^2 + |g|^2 <= 1 keeps that path passive. Isolation
    entries and the reflections of the other ports (absorptive: the on-path return loss;
    reflective: -1) are scaled down together if needed, until the largest singular value of S
    is 1; the result is a copy of a cached array.
    """
    return _throw_matrix(int(n_throws), int(on), float(il_db), float(iso_db), float(rl_db),
                         bool(absorptive), float(phase_deg)).copy()


@functools.lru_cache(maxsize=512)
def _throw_matrix(n_throws, on, il_db, iso_db, rl_db, absorptive, phase_deg):
    m = n_throws + 1
    u = np.exp(-1j * np.radians(phase_deg))
    t_on = 10 ** (-il_db / 20.0)
    g_on = 10 ** (-rl_db / 20.0)
    if t_on ** 2 + g_on ** 2 > 1.0 + 1e-12:
        raise ValueError(f"il {il_db} dB with return loss {rl_db} dB is not passive")
    path = np.zeros((m, m), dtype=complex)
    rest = np.full((m, m), 10 ** (-iso_db / 20.0) * u, dtype=complex)
    for k in range(m):
        rest[k, k] = g_on if absorptive else -1.0
    if on:
        for a in (0, on):
            for b in (0, on):
                rest[a, b] = 0.0
        path[0, 0] = path[on, on] = 1j * g_on * u
        path[0, on] = path[on, 0] = t_on * u

    def sv(a):
        return np.linalg.svd(path + a * rest, compute_uv=False)[0]

    lo, hi = 0.0, 1.0
    if sv(1.0) > 1.0:
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if sv(mid) <= 1.0 else (lo, mid)
    else:
        lo = 1.0
    out = path + lo * rest
    out.setflags(write=False)
    return out


class SPnT(Block):
    """Single-pole n-throw switch with logic control pins and a switching time.

    ``SPnT("U3", throws=4, controls=2, table={(0, 0): 1, (1, 0): 2, (0, 1): 3, (1, 1): 4},
    rfc="ANT", rf1="B1", ..., c1="V1", c2="V2")``. ``table`` maps control levels (c1, c2, ...) to
    the throw that conducts (0: all off; a missing entry or an X / Z level is all off).
    Per-throw S comes from ``il_db`` / ``iso_db`` / ``rl_db`` (flat over frequency) unless
    ``states`` maps throw -> (n+1)-port :class:`Network` (port 1 the common). After a control
    change the S matrix moves linearly from the old state to the new one over ``t_switch``
    (datasheet 10-90 % RF switching time); a change that arrives mid-transition starts from
    the old target.

    Supply: with ``vdd_min`` set and the ``vdd`` pin on a net, the switch is unpowered (every
    throw off, the state an X control gives) while that net is below ``vdd_min``, and takes the
    state its controls ask for when the supply comes back (over ``t_switch``, as any change).
    Decision: vault/Milestones/M8-mixed-signal/Decisions/Parts - supply behaviour.md.
    """

    category = "switch"

    t_switch = Param(100e-9, "s", "RF switching time")
    il_db = Param(0.5, "dB", "insertion loss of the on path")
    iso_db = Param(30.0, "dB", "isolation to and between off throws")
    rl_db = Param(20.0, "dB", "return loss of the on path")
    absorptive = Param(True, "", "off throws terminated (else reflective)")
    vdd_min = Param(None, "V", "lowest supply on vdd it switches at (None: not modelled)")

    def __init__(self, name, throws=4, controls=2, table=None, states=None, **kw):
        if type(self) is SPnT:
            attrs = {"rfc": RF(number="1")}
            for k in range(1, throws + 1):
                attrs[f"rf{k}"] = RF(number=str(k + 1))
            for k in range(1, controls + 1):
                attrs[f"c{k}"] = Digital(number=str(throws + 1 + k))
            attrs["vdd"] = Analog(number=str(throws + controls + 2))
            self.__class__ = type(f"SP{throws}T", (SPnT,), attrs)
        self.throws, self.controls = throws, controls
        if table is None:
            table = {tuple((k >> i) & 1 for i in range(controls)): k + 1
                     for k in range(min(throws, 2 ** controls))}
        self.table = {tuple(int(v) for v in key): int(on) for key, on in table.items()}
        self.states = states or {}
        super().__init__(name, **kw)

    def _s(self, on, f):
        net = self.states.get(on)
        if net is not None:
            cache = self.__dict__.setdefault("_scache", {})
            s = cache.get((on, f))
            if s is None:
                if len(cache) > 16384:
                    cache.clear()
                s = cache[(on, f)] = net.interp([f]).s[0]
            return s
        return throw_matrix(self.throws, on, self.il_db, self.iso_db, self.rl_db,
                            self.absorptive)

    def build(self, b):
        nets = [self.rfc.net, "GND"]
        for k in range(1, self.throws + 1):
            nets += [self.pin(f"rf{k}").net, "GND"]
        # the state a frequency-domain analysis sees: rf_initial if a test set one (a settled
        # run's state), else power-on, all throws off
        self._mix = self.__dict__.get("rf_initial") or (0, 0, 1.0)

        def s_func(f):
            a, c, k = self._mix
            return self._s(c, f) if k >= 1.0 else (1 - k) * self._s(a, f) + k * self._s(c, f)

        dc = Network([0.0, 1.0], np.stack([throw_matrix(self.throws, 0, self.il_db, self.iso_db,
                                                        self.rl_db, self.absorptive)] * 2))
        self._el = b._add(E.StateSParam(self.name, nets, dc, s_func))

    def _throw(self, levels):
        if any(v not in (0, 1) for v in levels):
            return 0
        return self.table.get(tuple(levels), 0)

    def _supply_edges(self, probe) -> list[tuple[float, bool]]:
        """[(t, powered from t on)] of the supply against ``vdd_min``; [] when not modelled."""
        if self.vdd_min is None or "vdd" not in self.pins() or not self.pin("vdd").connected:
            return []
        w = probe.wave(self.pin("vdd").net)
        if w is None:
            return []
        lo = float(self.vdd_min)
        up = np.asarray(w.y) >= lo
        edges = [(float(w.t[0]), bool(up[0]))]
        for i in np.flatnonzero(up[1:] != up[:-1]):
            t0, t1, v0, v1 = w.t[i], w.t[i + 1], w.y[i], w.y[i + 1]
            edges.append((float(t0 + (t1 - t0) * (lo - v0) / (v1 - v0)), bool(up[i + 1])))
        return edges

    def _timeline(self, probe):
        nets = [self.pin(f"c{k}").net for k in range(1, self.controls + 1)]
        power = self._supply_edges(probe)
        p_t = [t for t, _ in power]
        times = sorted({t for n in nets for t, _ in probe.events(n)} | set(p_t))
        tl, prev = [], None
        for t in times:
            k = bisect.bisect_right(p_t, t) - 1
            if power and not power[max(k, 0)][1]:
                on = 0  # unpowered: every throw off
            else:
                on = self._throw([probe.d(n, t) for n in nets])
            if on != prev:
                tl.append((t, prev if prev is not None else on, on))
                prev = on
        self._tl = tl
        self._tl_t = [t for t, _, _ in tl]
        return tl

    def rf_anchors(self, state):
        """State (old, new, x) as a weighted sum of settled states (S is linear in x)."""
        a, c, k = state
        if k >= 1.0:
            return [(1.0, (c, c, 1.0))]
        return [(1.0 - k, (a, a, 1.0)), (k, (c, c, 1.0))]

    def rf_set(self, state):
        self._mix = state

    def rf_times(self, probe):
        out = []
        for t, _a, _c in self._timeline(probe):
            out += [t + self.t_switch * k / 8.0 for k in range(9)]
        return out

    def rf_update(self, t, probe):
        if not hasattr(self, "_tl"):
            self._timeline(probe)
        k = bisect.bisect_right(self._tl_t, t) - 1
        if k < 0:
            self._mix = (0, 0, 1.0)
        else:
            te, a, c = self._tl[k]
            x = 1.0 if self.t_switch <= 0 else min((t - te) / self.t_switch, 1.0)
            self._mix = (a, c, round(x, 6))
        return self._mix


# amplifiers -----------------------------------------------------------------------------------
class RFAmp(Block):
    """Amplifier from S-parameters whose gain follows its supply.

    ``RFAmp("U2", "lna.s2p", inp="A", out="B", vdd="VDD_LNA")``. Transient side: the supply
    draws ``idd`` at ``v_idd`` (the data sheet's operating VDD; ``v_on`` when not given), a
    resistor from vdd to gnd (transient only) unless ``didd_dv`` gives the sheet's slope: then
    the current is ``idd + didd_dv (V - v_idd)`` down to ``v_off`` (or to where that line
    reaches 0 A, if higher) and falls linearly to 0 A at 0 V below it. ``tc_idd`` (A/degC)
    moves ``idd`` with ``temp`` from ``t_ref``. The gain thresholds ``v_on``/``v_off`` are
    separate from the draw (:meth:`supply_curve`). ``vdd`` may be the
    output net itself, for a part biased through its output (a bias choke from a held rail). RF side: S11, S12, S22 from the data;
    S21 moves linearly (complex) from ``s21_off_db`` (with the on phase) at ``v_off`` and below
    to the data at ``v_on`` and above. Linear (no compression) until stage C.
    """

    category = "amplifier"

    inp = RF(number="1")
    out = RF(number="2")
    vdd = Analog(number="3")
    gnd = Analog(number="4")
    idd = Param(50e-3, "A", "supply current at v_idd")
    v_idd = Param(None, "V", "supply voltage idd is given at (None: v_on)")
    didd_dv = Param(None, "A/V", "slope of the supply current at v_idd (None: a resistor)")
    tc_idd = Param(0.0, "A/degC", "temperature coefficient of idd")
    temp = Param(25.0, "degC", "ambient temperature")
    t_ref = Param(25.0, "degC", "temperature idd is given at")
    v_on = Param(4.5, "V", "supply voltage for full gain")
    v_off = Param(2.0, "V", "supply voltage below which the amplifier is off")
    s21_off_db = Param(-40.0, "dB", "|S21| with the supply off")

    def __init__(self, name, data, gnd="GND", **kw):
        self.network = data if isinstance(data, Network) else touchstone.read(Path(data))
        if self.network.n_ports != 2:
            raise ValueError(f"{name}: RFAmp needs a two-port")
        super().__init__(name, gnd=gnd, **kw)

    def build(self, b):
        # the supply draw, transient side only: vdd may be the RF output itself (a part biased
        # through its output choke), where the S-parameters already hold the bias network
        v, i = self.supply_curve()
        if len(v) == 2:  # through the origin: a resistor
            b.resistor(self.vdd, self.gnd, v[1] / i[1]).dc_only = True
        else:
            b.iv_load(self.vdd, self.gnd, v, i).dc_only = True
        self._k = self.__dict__.get("rf_initial", 1.0)  # a settled run's supply level, if set
        off = 10 ** (self.s21_off_db / 20.0)

        cache = {}

        def s_func(f):
            s0 = cache.get(f)
            if s0 is None:
                if len(cache) > 8192:
                    cache.clear()
                s0 = cache[f] = self.network.interp([f]).s[0]
            s = s0.copy()
            on = s[1, 0]
            s_off = off * on / abs(on) if abs(on) > 0 else off
            s[1, 0] = s_off + self._k * (on - s_off)
            return s

        self._el = b._add(E.StateSParam(self.name, [self.inp.net, "GND", self.out.net, "GND"],
                                        self.network, s_func))

    def supply_curve(self) -> tuple[list[float], list[float]]:
        """The supply draw as ``(volts, amps)`` rows, linear between them and past the last
        (:class:`~quirket.core.elements.IVLoad`). Two rows (0 V, 0 A and the operating point):
        a resistor."""
        v_idd = float(self.v_on if self.v_idd is None else self.v_idd)
        idd = float(self.idd) + float(self.tc_idd) * (float(self.temp) - float(self.t_ref))
        if v_idd <= 0 or idd <= 0:
            raise ValueError(f"{self.name}: idd ({idd:g} A at {self.temp:g} degC) and v_idd "
                             f"({v_idd:g} V) must be > 0")
        if self.didd_dv is None:
            return [0.0, v_idd], [0.0, idd]
        s = float(self.didd_dv)
        knee = max(float(self.v_off), 0.0)
        if s > 0:
            knee = max(knee, v_idd - idd / s)  # where the slope line reaches 0 A
        if knee >= v_idd:
            raise ValueError(f"{self.name}: the supply slope didd_dv ({s:g} A/V) reaches 0 A "
                             f"at or above v_idd ({v_idd:g} V); give v_off below v_idd")
        if knee <= 0:
            raise ValueError(f"{self.name}: with didd_dv, v_off (where the draw stops "
                             "following the slope) must be > 0")
        i_knee = idd + s * (knee - v_idd)
        return [0.0, knee, v_idd], [0.0, i_knee, idd]

    def rf_anchors(self, k):
        """S21 is linear in the supply level k: a weighted sum of off (0) and on (1)."""
        return [(1.0 - k, 0.0), (k, 1.0)] if 0.0 < k < 1.0 else [(1.0, float(k))]

    def rf_set(self, k):
        self._k = k

    def _level(self, v):
        if self.v_on <= self.v_off:
            return 1.0 if v >= self.v_on else 0.0
        return min(max((v - self.v_off) / (self.v_on - self.v_off), 0.0), 1.0)

    def rf_times(self, probe):
        w_p, w_n = probe.wave(self.vdd.net), probe.wave(self.gnd.net)
        if w_p is None:
            return []
        v = w_p.y - (w_n.at(w_p.t) if w_n is not None else 0.0)
        mid = w_p.t[(v > self.v_off) & (v < self.v_on)]
        if mid.size > 200:
            mid = mid[np.linspace(0, mid.size - 1, 200).astype(int)]
        return list(mid)

    def rf_update(self, t, probe):
        self._k = round(self._level(probe.v(self.vdd.net) - probe.v(self.gnd.net)), 4)
        return self._k
