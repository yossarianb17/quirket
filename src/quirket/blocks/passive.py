"""Generic two-terminal blocks. Positional form: ``Resistor("R1", "A", "B", 120.0)``."""

from __future__ import annotations

import math

from quirket.core.block import Analog, Block, Digital, Param
from quirket.core.elements import PWL, Tones


class _TwoTerminal(Block):
    _value_param = ""

    def __init__(self, name, a=None, b=None, value=None, **kw):
        names = list(self.pins())
        if a is not None:
            kw[names[0]] = a
        if b is not None:
            kw[names[1]] = b
        if value is not None:
            kw[self._value_param] = value
        super().__init__(name, **kw)


class Resistor(_TwoTerminal):

    category = "resistor"
    a = Analog(number="1")
    b = Analog(number="2")
    r = Param(1e3, "ohm", "resistance")
    _value_param = "r"

    def build(self, b):
        b.resistor(self.a, self.b, self.r, name=self.name)


class Potentiometer(Block):
    """A potentiometer or trimmer: track ``r`` from pin 1 to pin 3, wiper on pin 2 at
    ``position`` (0: at pin 1, 1: at pin 3). A knob is a setting, so the default is mid-track
    and a bench sets it (``[bench.NAME.params.R5] position = 0.8``). ``r_min`` is the end
    resistance each part of the track keeps (wiper contact)."""

    category = "resistor"
    a = Analog(number="1")
    w = Analog(number="2")
    b = Analog(number="3")
    r = Param(10e3, "ohm", "whole track resistance")
    position = Param(0.5, "", "wiper position along the track, 0 (pin 1) to 1 (pin 3)")
    r_min = Param(1.0, "ohm", "least resistance either part of the track keeps")

    def build(self, b):
        x = float(self.position)
        if not 0.0 <= x <= 1.0:
            raise ValueError(f"{self.name}: position {x:g} is outside 0 to 1")
        r, r_min = float(self.r), float(self.r_min)
        if self.a.connected and self.w.connected:
            b.resistor(self.a, self.w, max(r * x, r_min), name=f"{self.name}.A")
        if self.w.connected and self.b.connected:
            b.resistor(self.w, self.b, max(r * (1 - x), r_min), name=f"{self.name}.B")
        if self.a.connected and self.b.connected and not self.w.connected:
            b.resistor(self.a, self.b, r, name=f"{self.name}.T")


class Capacitor(_TwoTerminal):
    """A capacitor; ``esl`` and ``esr`` (0: none) put the part's own series inductance and
    resistance in series with it, so it resonates at 1 / (2 pi sqrt(esl c))."""

    category = "capacitor"
    a = Analog(number="1")
    b = Analog(number="2")
    c = Param(1e-9, "F", "capacitance")
    esl = Param(0.0, "H", "equivalent series inductance (0: none)")
    esr = Param(0.0, "ohm", "equivalent series resistance (0: none)")
    _value_param = "c"

    def build(self, b):
        x = self.a
        if self.esl:
            b.inductor(x, b.node("esl"), self.esl, name=f"{self.name}.esl")
            x = b.node("esl")
        if self.esr:
            b.resistor(x, b.node("esr"), self.esr, name=f"{self.name}.esr")
            x = b.node("esr")
        b.capacitor(x, self.b, self.c, name=self.name)


def _lossy_inductor(blk, b, ind, rs, cp, rp):
    """``ind`` in series with ``rs``, with ``cp`` and ``rp`` across both (0: left out)."""
    if rs:
        b.inductor(blk.a, b.node("rs"), ind, name=blk.name)
        b.resistor(b.node("rs"), blk.b, rs, name=f"{blk.name}.rs")
    else:
        b.inductor(blk.a, blk.b, ind, name=blk.name)
    if cp:
        b.capacitor(blk.a, blk.b, cp, name=f"{blk.name}.cp")
    if rp:
        b.resistor(blk.a, blk.b, rp, name=f"{blk.name}.rp")


class Inductor(_TwoTerminal):
    """An inductor; ``rs`` (winding resistance) in series, ``cp`` (self-capacitance, sets the
    self-resonance) and ``rp`` (core loss) across it. 0 leaves each out."""

    category = "inductor"
    a = Analog(number="1")
    b = Analog(number="2")
    l = Param(1e-6, "H", "inductance")
    rs = Param(0.0, "ohm", "series (winding) resistance (0: none)")
    cp = Param(0.0, "F", "self-capacitance across the part (0: none)")
    rp = Param(0.0, "ohm", "parallel (core loss) resistance (0: none)")
    _value_param = "l"

    def build(self, b):
        _lossy_inductor(self, b, self.l, self.rs, self.cp, self.rp)


class Diode(_TwoTerminal):

    category = "diode"
    a = Analog(number="1")
    k = Analog(number="2")
    i_s = Param(1e-14, "A", "saturation current")
    n = Param(1.0, "", "emission coefficient")
    cj = Param(0.0, "F", "junction capacitance (constant)")
    _value_param = "i_s"

    def build(self, b):
        b.diode(self.a, self.k, self.i_s, self.n, self.cj, name=self.name)


class VSource(Block):
    """Voltage source. ``dc`` volts, or ``pwl=[(t, v), ...]``."""

    category = "source"

    p = Analog(number="1")
    n = Analog(number="2")
    dc = Param(0.0, "V", "DC value")
    pwl = Param(None, "", "list of (t, v) points; overrides dc")

    def __init__(self, name, p=None, n=None, **kw):
        if p is not None:
            kw["p"] = p
        if n is not None:
            kw["n"] = n
        super().__init__(name, **kw)

    def build(self, b):
        value = PWL(self.pwl) if self.pwl else self.dc
        b.vsource(self.p, self.n, value, name=self.name)


class VPulse(VSource):
    """Trapezoid pulse train v1 -> v2 (SPICE PULSE shape, written out as PWL)."""

    v1 = Param(0.0, "V", "initial level")
    v2 = Param(1.0, "V", "pulsed level")
    td = Param(0.0, "s", "delay")
    tr = Param(1e-9, "s", "rise time")
    tf = Param(1e-9, "s", "fall time")
    pw = Param(1e-6, "s", "pulse width")
    per = Param(2e-6, "s", "period")
    n_pulses = Param(1, "", "number of pulses")

    def build(self, b):
        pts = [(0.0, self.v1)]
        for k in range(int(self.n_pulses)):
            t0 = self.td + k * self.per
            pts += [(t0, self.v1), (t0 + self.tr, self.v2), (t0 + self.tr + self.pw, self.v2),
                    (t0 + self.tr + self.pw + self.tf, self.v1)]
        b.vsource(self.p, self.n, PWL(pts), name=self.name)


class SineSource(Block):
    """A signal generator as a waveform: carrier(s) ``f`` at ``p_dbm`` available power behind
    ``z0``. ``p_dbm`` is a number or ``(t, dBm)`` points (None for off), the amplitude linear
    between points, as :class:`quirket.rf.blocks.RFSource` takes it; this one is solved in the
    transient, so circuits that mix, switch or sample the signal see the waveform."""

    category = "source"

    p = Analog(number="1")
    n = Analog(number="2")
    f = Param(1e6, "Hz", "carrier frequency, or a list of carriers")
    p_dbm = Param(-20.0, "dBm", "available power of each carrier, or [(t, dBm), ...]")
    z0 = Param(50.0, "ohm", "source impedance")

    def __init__(self, name, p=None, n=None, **kw):
        if p is not None:
            kw["p"] = p
        if n is not None:
            kw["n"] = n
        super().__init__(name, **kw)

    def amplitude(self, dbm) -> float:
        """Open-circuit peak volts for ``dbm`` available into ``z0``."""
        if dbm is None or dbm == -math.inf:
            return 0.0
        return 2.0 * math.sqrt(2.0 * float(self.z0) * 1e-3 * 10 ** (float(dbm) / 10))

    def build(self, b):
        fs = self.f if isinstance(self.f, (list, tuple)) else [self.f]
        pd = self.p_dbm
        if isinstance(pd, (list, tuple)):
            amp = PWL([(t, self.amplitude(d)) for t, d in pd])
            if len(amp.t) == 1:
                amp = amp.v[0]
        else:
            amp = self.amplitude(pd)
        mid = b.node("emf")
        b.vsource(mid, self.n, Tones([(float(f), amp) for f in fs]), name=self.name)
        b.resistor(mid, self.p, self.z0)


class ISource(Block):
    """DC current ``dc`` flowing from p through the source to n."""

    category = "source"

    p = Analog(number="1")
    n = Analog(number="2")
    dc = Param(0.0, "A", "DC value")

    def __init__(self, name, p=None, n=None, **kw):
        if p is not None:
            kw["p"] = p
        if n is not None:
            kw["n"] = n
        super().__init__(name, **kw)

    def build(self, b):
        b.isource(self.p, self.n, self.dc, name=self.name)


class Pull(Block):
    """A pull resistor on a digital net, as a weak level: 'H' (pull-up) or 'L' (pull-down).

    Any strong driver on the net wins, as with a real pull resistor; against another weak pull
    the two settle as a divider (``quirket.core.digital.resolve_weak``). The resistor's supply
    current while a driver holds the net against it is not modelled (at most rail / r).
    """

    category = "resistor"

    y = Digital(out=True, number="2")
    rail = Analog(number="1")
    level = Param("H", "", "'H' for a pull-up, 'L' for a pull-down")
    r = Param(10e3, "ohm", "resistance: settles a disagreement with another pull as a divider "
              "(no analog current)")

    async def process(self):
        self.y.set(self.level, r=float(self.r))


class LogicInput(Block):
    """A logic input on a net that analog parts hold (a strap to a filtered supply, a divider):
    the net's voltage read against input thresholds, high above ``v_ih`` and low below ``v_il``
    (hysteresis between), on its own digital net. ``quirket.library.bridge_analog_inputs``
    inserts these. The default thresholds are the TTL levels CMOS logic at 3.3-5 V accepts; a
    clock or data signal with timing to keep wants its receiving part's own thresholds."""

    category = "connector"

    a = Analog(number="1")
    y = Digital(out=True, number="2")
    v_ih = Param(2.0, "V", "input high threshold")
    v_il = Param(0.8, "V", "input low threshold")

    def build(self, b):
        b.watch(self.a, self.v_ih, self.v_il, lambda level, t: self.y.set(level))


class LogicOutput(Block):
    """A logic output on a net that analog parts load (a transistor base, a MOSFET level
    shifter, a resistor divider): the output's level from its own digital net ``y`` drives
    the analog net ``a``, pulled to ``hi`` through ``r_oh`` or to ``lo`` through ``r_ol``
    (push-pull, high impedance on 'Z'), or for an ``open_drain`` output only to ``lo``. The
    net's voltage is fed back onto ``y`` as a weak level (``v_ih`` / ``v_il``), so the part
    (an I2C target reading SDA) sees the bus as the analog side holds it; any strong level
    from the part wins. ``quirket.library.bridge_analog_outputs`` inserts these."""

    category = "connector"

    y = Digital(out=True, number="1")
    a = Analog(number="2")
    hi = Analog(number="3")
    lo = Analog(number="4")
    r_oh = Param(25.0, "ohm", "output resistance driving high")
    r_ol = Param(25.0, "ohm", "output resistance driving low")
    t_out = Param(2e-9, "s", "output transition time")
    open_drain = Param(False, "", "only pull low")
    v_ih = Param(2.0, "V", "level read back as high above this")
    v_il = Param(0.8, "V", "level read back as low below this")

    def build(self, b):
        if self.open_drain:
            self.sw = b.switch(self.a, self.lo, self.r_ol, t_ramp=self.t_out)
            self.drv = None
        else:
            self.drv = b.driver(self.a, self.hi, self.lo, self.r_oh, self.r_ol, t_rise=self.t_out,
                                init=0, enable=False)
        self._on = None
        b.watch(self.a, self.v_ih, self.v_il, self._read_back)

    def _read_back(self, level, t):
        self.y.set("H" if level == 1 else "L")

    def _apply(self, level):
        if level == self._on:
            return
        self._on = level
        if self.drv is None:
            self.sw.set(1 if level == 0 else 0)
        elif level in (0, 1):
            self.drv.set(level)
            self.drv.enable(True)
        else:
            self.drv.enable(False)

    def _level(self):
        # only a strong level is driven onto the analog net: a part's weak internal pull
        # (an expander pin set as an input) is high impedance there, as the analog parts on
        # the net (a pull-down resistor, say) outweigh it
        me = (self.name, "y")
        if not self._kernel.strong_without(self.y.net, me):
            return "Z"
        return self._kernel.level_without(self.y.net, me)

    def _driven(self, driver, level, t):
        if driver != (self.name, "y"):
            self._apply(self._level())

    async def process(self):
        if self.y.connected:
            self._kernel.listen_drivers(self.y.net, self._driven)
            self._apply(self._level())


class Tie(Block):
    """A digital input strapped to a supply rail: a constant strong level (1 or 0) on its own
    digital net. ``quirket.library.tie_rail_inputs`` inserts these where a schematic wires a
    logic input (an enable, say) straight to +5V or GND. The input draws no modelled current.
    """

    category = "connector"

    y = Digital(out=True, number="2")
    rail = Analog(number="1")
    level = Param(1, "", "1 for a rail above ground, 0 for ground")

    async def process(self):
        self.y.set(self.level)
