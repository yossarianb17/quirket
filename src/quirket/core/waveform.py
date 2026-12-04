"""Waveforms, digital traces, eye diagrams and the run result."""

from __future__ import annotations

import numpy as np


class Waveform:
    """Sampled analog signal on a (non-uniform) time grid; supports arithmetic."""

    def __init__(self, t, y, name: str = ""):
        self.t = np.asarray(t, dtype=float)
        self.y = np.asarray(y, dtype=float)
        self.name = name

    def __len__(self):
        return len(self.t)

    def at(self, t):
        return np.interp(t, self.t, self.y)

    def _binary(self, other, op, sym):
        if isinstance(other, Waveform):
            if len(other.t) == len(self.t) and np.array_equal(other.t, self.t):
                t = self.t
                a, b = self.y, other.y
            else:
                t = np.union1d(self.t, other.t)
                a, b = self.at(t), other.at(t)
            return Waveform(t, op(a, b), f"({self.name}{sym}{other.name})")
        return Waveform(self.t, op(self.y, other), f"({self.name}{sym}{other})")

    def __sub__(self, o):
        return self._binary(o, np.subtract, "-")

    def __add__(self, o):
        return self._binary(o, np.add, "+")

    def __mul__(self, o):
        return self._binary(o, np.multiply, "*")

    def __truediv__(self, o):
        return self._binary(o, np.divide, "/")

    def __neg__(self):
        return Waveform(self.t, -self.y, f"-{self.name}")

    def crossings(self, level=0.0, direction=0):
        """Interpolated times where the signal crosses ``level`` (+1 rising, -1 falling, 0 both)."""
        y = self.y - level
        s = np.sign(y)
        # treat exact zeros as belonging to the previous sign
        for i in range(1, len(s)):
            if s[i] == 0:
                s[i] = s[i - 1]
        idx = np.nonzero(s[:-1] * s[1:] < 0)[0]
        if direction:
            idx = idx[np.sign(y[idx + 1]) == np.sign(direction)]
        t0, t1, y0, y1 = self.t[idx], self.t[idx + 1], y[idx], y[idx + 1]
        return t0 - y0 * (t1 - t0) / (y1 - y0)

    def window(self, t0, t1):
        m = (self.t >= t0) & (self.t <= t1)
        return Waveform(self.t[m], self.y[m], self.name)

    def resample(self, t):
        return Waveform(t, self.at(t), self.name)

    @property
    def min(self):
        return float(self.y.min())

    @property
    def max(self):
        return float(self.y.max())

    def plot(self, ax=None, scale_t=1.0, **kw):
        import matplotlib.pyplot as plt

        ax = ax or plt.gca()
        ax.plot(self.t * scale_t, self.y, label=kw.pop("label", self.name), **kw)
        return ax


class DigitalTrace:
    """Level changes of a digital net: list of (t, level)."""

    def __init__(self, events, name=""):
        self.events = list(events)
        self.name = name

    def at(self, t):
        lv = "Z"
        for te, v in self.events:
            if te <= t:
                lv = v
            else:
                break
        return lv

    def edges(self, direction=0):
        out = []
        prev = None
        for te, v in self.events:
            edge = prev in (0, 1) and v in (0, 1) and v != prev
            if edge and (direction == 0 or (direction > 0) == (v == 1)):
                out.append(te)
            prev = v
        return np.array(out)

    def to_waveform(self, stop, lo=0.0, hi=1.0):
        t, y = [], []
        prev = lo
        for te, v in self.events:
            val = hi if v == 1 else lo if v == 0 else (lo + hi) / 2
            t += [te, te]
            y += [prev, val]
            prev = val
        t.append(stop)
        y.append(prev)
        return Waveform(t, y, self.name)


class Eye:
    """Eye diagram of ``wave`` folded at the bit period, classified by the sent bits.

    ``bits`` is a list of (t_start, bit) for each unit interval at the transmitter and
    ``delay`` the transmitter-to-observation delay, found from edge crossings if not given.
    Height and width are measured at the decision threshold ``vth`` (0 V for differential).
    """

    def __init__(self, wave: Waveform, bit: float, bits=None, delay=None, vth=0.0,
                 window=(0.2, 0.2), n_phase=200):
        self.wave, self.bit, self.vth = wave, bit, vth
        self.bits = bits
        if delay is None and bits is not None:
            delay = self._estimate_delay()
        self.delay = delay or 0.0
        self.phases = np.linspace(0.0, 1.0, n_phase, endpoint=False)
        self.heights = np.full(n_phase, np.nan)
        self.lo_one = np.full(n_phase, np.nan)
        self.hi_zero = np.full(n_phase, np.nan)
        if bits is not None:
            ts = np.array([b[0] for b in bits]) + self.delay
            vals = np.array([b[1] for b in bits])
            keep = (ts >= wave.t[0]) & (ts + bit <= wave.t[-1])
            ts, vals = ts[keep], vals[keep]
            for k, ph in enumerate(self.phases):
                v = wave.at(ts + ph * bit)
                ones, zeros = v[vals == 1], v[vals == 0]
                if len(ones) and len(zeros):
                    self.lo_one[k] = ones.min()
                    self.hi_zero[k] = zeros.max()
                    self.heights[k] = ones.min() - zeros.max()
            self.n_bits = len(ts)
        else:
            self.n_bits = 0

    def _estimate_delay(self):
        """Transmitter-to-observation delay.

        The first edge after idle is unambiguous even when the delay spans many UIs, so it
        gives a first guess; each later edge is then paired with the crossing nearest to its
        expected arrival, and the median of those delays is used.
        """
        edges_tx = [self.bits[k][0] for k in range(len(self.bits))
                    if k == 0 or self.bits[k][1] != self.bits[k - 1][1]]
        rx = self.wave.crossings(self.vth)
        if not len(edges_tx) or not len(rx):
            return 0.0
        rx_after = rx[rx > edges_tx[0]]
        if not len(rx_after):
            return 0.0
        d0 = float(rx_after[0] - edges_tx[0])
        d = []
        for te in edges_tx:
            j = int(np.argmin(np.abs(rx - (te + d0))))
            if abs(rx[j] - (te + d0)) < 0.5 * self.bit:
                d.append(rx[j] - te)
        return float(np.median(d)) if d else d0

    @property
    def height(self) -> float:
        """Largest vertical opening over the sampling phase (V); negative means closed."""
        return float(np.nanmax(self.heights)) if self.n_bits else float("nan")

    @property
    def height_center(self) -> float:
        k = int(np.argmin(np.abs(self.phases - 0.5)))
        return float(self.heights[k])

    def width(self, margin: float = 0.0) -> float:
        """Fraction of the UI where the opening exceeds ``margin`` around ``vth``."""
        ok = (self.lo_one - self.vth > margin / 2) & (self.vth - self.hi_zero > margin / 2)
        return float(np.mean(ok)) if self.n_bits else float("nan")

    def plot(self, ax=None, n_ui=2, max_traces=400, **kw):
        import matplotlib.pyplot as plt

        ax = ax or plt.gca()
        w = self.wave
        t0 = (self.bits[0][0] if self.bits else w.t[0]) + self.delay - 0.5 * self.bit
        n = int((w.t[-1] - t0) // self.bit) - n_ui
        step = max(1, n // max_traces)
        tt = np.linspace(0, n_ui * self.bit, 200 * n_ui)
        for k in range(0, max(n, 0), step):
            ts = t0 + k * self.bit
            if ts < w.t[0]:
                continue
            ax.plot(tt / self.bit, w.at(ts + tt), color=kw.get("color", "C0"), alpha=0.15, lw=0.8)
        ax.axhline(self.vth, color="k", lw=0.5)
        ax.set_xlabel("time (UI)")
        ax.set_ylabel("V")
        return ax


class Result:
    """What ``Circuit.run`` returns."""

    def __init__(self, circuit, times, rec, rec_names, kernel, engine, stop):
        self.circuit = circuit
        self.t = times
        self._rec = rec
        self._col = {n: i for i, n in enumerate(rec_names)}
        self.kernel = kernel
        self.engine = engine
        self.stop = stop
        self.stats = dict(engine.stats)
        self.stats["digital_events"] = kernel.n_events
        self.stats["late_events"] = kernel.late_events

    def v(self, net: str) -> Waveform:
        if net in ("GND", "0", "gnd"):
            return Waveform(self.t, np.zeros_like(self.t), net)
        if net not in self._col:
            raise KeyError(f"net {net!r} was not recorded")
        return Waveform(self.t, self._rec[:, self._col[net]], net)

    def i(self, source: str) -> Waveform:
        """Current through a voltage source element (into its + terminal from the circuit)."""
        key = "#i:" + source
        if key not in self._col:
            raise KeyError(f"current of {source!r} was not recorded")
        return Waveform(self.t, self._rec[:, self._col[key]], f"i({source})")

    def d(self, net: str) -> DigitalTrace:
        return DigitalTrace(self.kernel.history.get(net, []), net)

    def transactions(self, net: str) -> list:
        """The transfers delivered on a ``Bus`` net, in delivery order
        (:class:`quirket.core.digital.Transaction`)."""
        return list(self.kernel.transactions.get(net, []))

    def block(self, name: str):
        return self.circuit.blocks[name]

    def eye(self, wave: Waveform, bit: float, bits=None, **kw) -> Eye:
        return Eye(wave, bit, bits=bits, **kw)

    def supply_current(self, source: str, t0=None, t1=None) -> float:
        """Average current delivered by voltage source ``source`` over [t0, t1] (A)."""
        w = -self.i(source)
        t0 = self.t[0] if t0 is None else t0
        t1 = self.t[-1] if t1 is None else t1
        m = (self.t >= t0) & (self.t <= t1)
        return _avg(self.t[m], w.y[m])

    def supply_breakdown(self, net: str, t0=None, t1=None) -> dict[str, float]:
        return supply_breakdown(self, net, t0, t1)


def _avg(t, y):
    if len(t) < 2:
        return float(y[0]) if len(y) else 0.0
    return float(np.trapezoid(y, t) / (t[-1] - t[0]))


def element_current(res: Result, el, node: str):
    """Current from ``node`` into element ``el`` vs time (needs ``run(record="all")``)."""
    from quirket.core import elements as E

    def v(n):
        return res.v(n).y

    def br(k=0):
        return res._rec[:, res._col[f"#i:{el.name}" + (f":{k}" if k else "")]]

    t = res.t
    nodes = el.nodes
    zero = np.zeros_like(t)
    if node not in nodes:
        return zero
    sign = 1.0 if nodes.index(node) == 0 else -1.0
    if isinstance(el, E.Resistor):
        return sign * (v(nodes[0]) - v(nodes[1])) / el.r
    if isinstance(el, E.Capacitor):
        return sign * el.c * np.gradient(v(nodes[0]) - v(nodes[1]), t)
    if isinstance(el, E.ISource):
        return sign * np.array([el.i(tt) for tt in t])
    if isinstance(el, (E.VSource, E.Inductor)):
        return sign * br()
    if isinstance(el, E.Diode):
        vd = v(nodes[0]) - v(nodes[1])
        return sign * el.i_s * (np.exp(np.minimum(vd / el.nvt, 200.0)) - 1.0)
    if isinstance(el, E.SwitchedStage):
        hi, out, lo = nodes
        s = np.array([el.s(tt) for tt in t])
        if node == hi:
            return el.g_up * s * (v(hi) - v(out))
        if node == lo:
            return -el.g_dn * (1 - s) * (v(out) - v(lo))
        return -el.g_up * s * (v(hi) - v(out)) + el.g_dn * (1 - s) * (v(out) - v(lo))
    if isinstance(el, E.TLine):
        k = nodes.index(node)
        i = br(0) if k < 2 else br(1)
        return i if k % 2 == 0 else -i
    raise TypeError(f"no current model for {type(el).__name__}")


def supply_breakdown(res: Result, net: str, t0=None, t1=None) -> dict[str, float]:
    """Average current drawn from ``net`` by each block over [t0, t1] (A), largest first."""
    t = res.t
    t0 = t[0] if t0 is None else t0
    t1 = t[-1] if t1 is None else t1
    m = (t >= t0) & (t <= t1)
    out: dict[str, float] = {}
    for el in res.circuit._elements:
        if net not in el.nodes:
            continue
        from quirket.core import elements as E

        if isinstance(el, E.VSource):
            continue  # the source itself
        i = element_current(res, el, net)
        blk = getattr(el, "block", el.name)
        out[blk] = out.get(blk, 0.0) + _avg(t[m], i[m])
    return dict(sorted(out.items(), key=lambda kv: -abs(kv[1])))
