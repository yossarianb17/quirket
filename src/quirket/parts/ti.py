"""Texas Instruments models: RS-422 line driver and receiver, Schmitt-trigger logic.

AM26C31: TI SLLS103P (revised March 2024). AM26C32: TI SLLS104M (revised October 2023).
SN74LVC2G17: TI SCES381O (revised November 2026). SN74LVC1G14: TI SCES218AA (revised October
2025). SN74AC74: TI SCAS521H (revised June 2025). SN74CBT3253: TI SCDS123B (SN74CBT3253C,
revised January 2007). SN74LVC1G00: TI SCES212AC. PCA9554A: TI SCPS127F (March 2021).
LMC6482: TI SNOS674J (revised September 2024). LM380: TI SNAS546C (revised April 2013).
Model note for the last two: vault/Shared/Models/Audio and op-amps.md.
Model notes and fits: vault/Shared/Models/AM26C31.md, vault/Shared/Models/AM26C32.md.
"""

from __future__ import annotations

from typing import ClassVar

from quirket.core.block import Analog, Block, Digital, Param, Powered
from quirket.digital.i2c import I2CTarget


class AM26C31(Block):
    """One channel of the AM26C31 quadruple differential line driver, with its enables.

    SLLS103P section 5.5 (typ, VCC = 5 V): VOL 0.2 V at 20 mA; |VOD| 3.1 V into 100 ohm;
    ICC 100 uA per package with no load. Section 5.7: tPLH/tPHL 7 ns typ; differential
    tr/tf 5 ns typ. The output is a push-pull stage whose pull-down (10 ohm) fits VOL and whose
    pull-up (51 ohm) fits |VOD| typ; with it VOH at -20 mA is 3.97 V (datasheet typ 3.4 V).
    ``t_ramp`` is calibrated by validation/benches/calibrate_am26c31.py so the differential
    10-90 % time into 100 ohm is 5 ns.

    Enables (section 4 and table 7-1, shared by all four drivers of a package): G (pin 4,
    active high) and G# (pin 12, active low). Outputs drive when G is high or G# is low, and
    are high impedance (both legs off) when G is low and G# is high. A floating or unknown
    enable level counts as not enabling. With neither enable pin connected the driver is always
    on (benches that leave them out). An unconnected one of the two is taken as inactive. Enable
    and disable take effect after tPZH/tPZL 10 ns and tPHZ/tPLZ 7 ns typ (section 5.7); the
    level at t = 0 applies at once. Off-state leakage (IOZ <= 20 uA) is not modelled.
    """

    A = Digital(number="1")
    Y = Analog(number="2")
    Z = Analog(number="3")
    VCC = Analog(number="16")
    GND = Analog(number="8")
    G = Digital(number="4")
    G_N = Digital(number="12")

    r_up = Param(51.3, "ohm", "pull-up resistance (fits |VOD| = 3.1 V into 100 ohm, SLLS103P 5.5)")
    r_dn = Param(10.0, "ohm", "pull-down resistance (fits VOL = 0.2 V at 20 mA, SLLS103P 5.5)")
    t_pd = Param(7e-9, "s", "propagation delay A to Y/Z, typ (SLLS103P 5.7)")
    t_ramp = Param(5.6675e-9, "s", "output control ramp; gives tr(OD) = 5 ns typ (calibrated)")
    i_q = Param(25e-6, "A", "quiescent supply current per channel (100 uA per package, 5.5)")
    t_en = Param(10e-9, "s", "output enable time tPZH / tPZL, typ (SLLS103P 5.7)")
    t_dis = Param(7e-9, "s", "output disable time tPHZ / tPLZ, typ (SLLS103P 5.7)")

    def build(self, b):
        # None: no enable pins, always on; False: off until the enable nets have levels
        en0 = (False if self.G.connected or self.G_N.connected else None)
        self.enabled = en0
        self.out_y = b.driver(self.Y, rail_hi=self.VCC, rail_lo=self.GND, r_up=self.r_up,
                              r_dn=self.r_dn, t_rise=self.t_ramp, init=1, enable=en0)
        self.out_z = b.driver(self.Z, rail_hi=self.VCC, rail_lo=self.GND, r_up=self.r_up,
                              r_dn=self.r_dn, t_rise=self.t_ramp, init=0, enable=en0)
        if self.i_q:
            b.isource(self.VCC, self.GND, self.i_q)

    def enable_state(self) -> bool:
        """Table 7-1: on when G is high or G# is low."""
        g = self.G.value if self.G.connected else 0
        g_n = self.G_N.value if self.G_N.connected else 1
        return g == 1 or g_n == 0

    @Block.on(A)
    def a_changed(self, level, t):
        hi = 1 if level == 1 else 0
        self.out_y.set(hi, after=self.t_pd)
        self.out_z.set(1 - hi, after=self.t_pd)

    @Block.on(G)
    @Block.on(G_N)
    def enable_changed(self, level, t):
        on = self.enable_state()
        if on == self.enabled:
            return
        self.enabled = on
        after = 0.0 if t <= 0.0 else (self.t_en if on else self.t_dis)
        self.out_y.enable(on, after=after)
        self.out_z.enable(on, after=after)


class AM26C32(Block):
    """One channel of the AM26C32 quadruple differential line receiver (enable assumed active).

    SLLS104M section 5.6: ri 17 kohm typ (one input to ground), hysteresis 60 mV typ,
    |VIT| <= 200 mV; section 5.7: tPLH/tPHL 17 ns typ; ICC 10 mA typ per package.
    Inputs: ri from each input to an internal mid-supply bias. Input capacitance is not in the
    datasheet; 5 pF is an assumption (confirmed: no). Open inputs give a high output
    (section 3, fail-safe): the comparator starts high and holds inside the hysteresis band.
    """

    A = Analog(number="2")
    B = Analog(number="1")
    Y = Digital(out=True, number="3")
    VCC = Analog(number="16")
    GND = Analog(number="8")

    r_in = Param(17e3, "ohm", "input resistance, typ (SLLS104M 5.6)")
    c_in = Param(5e-12, "F", "input capacitance (assumption, not in datasheet)")
    r_bias = Param(4e3, "ohm", "internal bias divider, each leg (assumption)")
    hyst = Param(60e-3, "V", "input hysteresis, typ (SLLS104M 5.6)")
    v_offset = Param(0.0, "V", "threshold centre (VIT+ <= 0.2 V, VIT- >= -0.2 V)")
    t_pd = Param(17e-9, "s", "propagation delay, typ (SLLS104M 5.7)")
    i_q = Param(2.5e-3, "A", "quiescent supply per channel incl. bias divider (10 mA / package)")

    def build(self, b):
        bias = b.node("bias")
        b.resistor(self.VCC, bias, self.r_bias)
        b.resistor(bias, self.GND, self.r_bias)
        b.resistor(self.A, bias, self.r_in)
        b.resistor(self.B, bias, self.r_in)
        if self.c_in:
            b.capacitor(self.A, self.GND, self.c_in)
            b.capacitor(self.B, self.GND, self.c_in)
        i_div = 5.0 / (2 * self.r_bias)
        if self.i_q > i_div:
            b.isource(self.VCC, self.GND, self.i_q - i_div)
        b.watch(self.A - self.B, high=self.v_offset + self.hyst / 2,
                low=self.v_offset - self.hyst / 2, on_change=self.input_changed, init=1)

    def input_changed(self, level, t):
        self.Y.set(level, after=self.t_pd)


def am26c31_channels(ref: str, pin_net: dict[str, str], **params):
    """Split an AM26C31 package (pin number -> net) into four channel blocks.

    SLLS103P pin functions: 1A=1 1Y=2 1Z=3 G=4 2Z=5 2Y=6 2A=7 GND=8 3A=9 3Y=10 3Z=11 G#=12
    4Z=13 4Y=14 4A=15 VCC=16.
    """
    m = {1: ("1", "2", "3"), 2: ("7", "6", "5"), 3: ("9", "10", "11"), 4: ("15", "14", "13")}
    out = []
    for ch, (a, y, z) in m.items():
        if not pin_net.get(a):
            continue
        out.append(AM26C31(f"{ref}.{ch}", A=pin_net.get(a), Y=pin_net.get(y), Z=pin_net.get(z),
                           VCC=pin_net.get("16"), GND=pin_net.get("8"), G=pin_net.get("4"),
                           G_N=pin_net.get("12"), **params))
    return out


def am26c32_channels(ref: str, pin_net: dict[str, str], **params):
    """Split an AM26C32 package into four channel blocks.

    SLLS104M pin functions: 1B=1 1A=2 1Y=3 G=4 2Y=5 2A=6 2B=7 GND=8 3B=9 3A=10 3Y=11 G#=12
    4Y=13 4A=14 4B=15 VCC=16.
    """
    m = {1: ("2", "1", "3"), 2: ("6", "7", "5"), 3: ("10", "9", "11"), 4: ("14", "15", "13")}
    out = []
    for ch, (a, bb, y) in m.items():
        if not pin_net.get(a):
            continue
        out.append(AM26C32(f"{ref}.{ch}", A=pin_net.get(a), B=pin_net.get(bb), Y=pin_net.get(y),
                           VCC=pin_net.get("16"), GND=pin_net.get("8"), **params))
    return out


# Schmitt-trigger logic ---------------------------------------------------------------------
class _Schmitt(Powered, Block):
    """Schmitt-trigger gates: each input in ``GATES`` (input pin -> (output pin, inverting))
    switches its output when it crosses VT+ going up or VT- going down, after ``t_pd``.

    An input on an analog net watches the voltage. An input on a net that only logic drives
    is a logic input instead (``logic_inputs``; :func:`quirket.library.adapt_logic_inputs`
    picks it), since a logic edge crosses both thresholds at once. Below ``vcc_min`` on VCC the
    outputs are unknown (:class:`~quirket.core.block.Powered`). Supply current and output
    drive strength are not modelled; outputs are logic levels.
    """

    GATES: ClassVar[dict] = {}
    vt_hi = Param(0.0, "V", "positive-going threshold VT+")
    vt_lo = Param(0.0, "V", "negative-going threshold VT-")
    t_pd = Param(0.0, "s", "propagation delay A to Y")

    def __init__(self, name, logic_inputs=(), **kw):
        logic = [p for p in logic_inputs if p in self.GATES]
        self.schmitt_class = type(self)
        if logic:
            base = type(self)
            attrs = {p: Digital(number=base.pins()[p].number) for p in logic}
            self.__class__ = type(base.__name__, (base,), attrs)
        self.logic_inputs = tuple(logic)
        super().__init__(name, **kw)

    def build(self, b):
        for a in self.GATES:
            pin = self.pin(a)
            if pin.connected and a not in self.logic_inputs:
                b.watch(pin, self.vt_hi, self.vt_lo, self._edge(a), init=0)

    def _edge(self, a):
        y, inv = self.GATES[a]

        def on_change(level, t):
            self.pin(y).set(1 - level if inv else level, after=self.t_pd)
        return on_change

    def handlers(self):
        yield from super().handlers()
        for a in self.logic_inputs:
            cb = self._edge(a)
            yield a, lambda level, t, cb=cb: cb(level, t) if level in (0, 1) else None


class SN74LVC2G17(_Schmitt):
    """Dual Schmitt-trigger buffer, SC70 / SOT-23 6-pin (SCES381O fig. 4-1: 1A 1, GND 2, 2A 3,
    2Y 4, VCC 5, 1Y 6; table 4-1 swaps the 2A and GND descriptions, the figure is used).
    Thresholds at VCC = 3 V (section 5.5): VT+ 1.3-2.0 V, VT- 0.8-1.3 V; the model takes the
    middle of each range. tpd 2.2-5.4 ns at 3.3 V (5.6); the middle, 3.8 ns."""

    category = "ic"
    GATES: ClassVar[dict] = {"A1": ("Y1", False), "A2": ("Y2", False)}
    A1 = Analog(number="1")
    Y1 = Digital(out=True, number="6")
    A2 = Analog(number="3")
    Y2 = Digital(out=True, number="4")
    VCC = Analog(number="5")
    GND = Analog(number="2")
    vt_hi = Param(1.65, "V", "VT+ at VCC 3 V, middle of 1.3-2.0 V (SCES381O 5.5)")
    vt_lo = Param(1.05, "V", "VT- at VCC 3 V, middle of 0.8-1.3 V (SCES381O 5.5)")
    t_pd = Param(3.8e-9, "s", "tpd at 3.3 V, middle of 2.2-5.4 ns (SCES381O 5.6)")
    vcc_min = Param(1.65, "V", "VCC min, operating 1.65-5.5 V (SCES381O, recommended "
                    "operating conditions)")


class SN74LVC1G14(_Schmitt):
    """Single Schmitt-trigger inverter, SC70 / SOT-23 5-pin (SCES218AA table 4-1: A 2, GND 3,
    Y 4, VCC 5, NC 1). Thresholds at VCC = 3 V (section 5.5): VT+ 1.5-1.87 V, VT- 0.84-1.14 V;
    the model takes the middle of each range. tpd 1.5-4.6 ns at 3.3 V, CL 15 pF (5.6); the
    middle, 3.05 ns."""

    category = "ic"
    GATES: ClassVar[dict] = {"A": ("Y", True)}
    A = Analog(number="2")
    Y = Digital(out=True, number="4")
    VCC = Analog(number="5")
    GND = Analog(number="3")
    vt_hi = Param(1.685, "V", "VT+ at VCC 3 V, middle of 1.5-1.87 V (SCES218AA 5.5)")
    vt_lo = Param(0.99, "V", "VT- at VCC 3 V, middle of 0.84-1.14 V (SCES218AA 5.5)")
    t_pd = Param(3.05e-9, "s", "tpd at 3.3 V, middle of 1.5-4.6 ns (SCES218AA 5.6)")
    vcc_min = Param(1.65, "V", "VCC min, operating 1.65-5.5 V (SCES218AA, recommended "
                    "operating conditions)")


# Supply-dependent timing -------------------------------------------------------------------
def at_vcc(vcc: float, v_lo: float, x_lo: float, v_hi: float, x_hi: float) -> float:
    """A datasheet figure given at two supplies, linear in VCC between them and held at the
    nearer one outside (a model choice: the datasheets give only the two columns)."""
    if vcc <= v_lo:
        return x_lo
    if vcc >= v_hi:
        return x_hi
    return x_lo + (x_hi - x_lo) * (vcc - v_lo) / (v_hi - v_lo)


class SN74AC74(Block):
    """Dual positive-edge D flip-flop with preset and clear, 14-pin (SCAS521H sec. 4: 1CLR 1,
    1D 2, 1CLK 3, 1PRE 4, 1Q 5, 1Q' 6, GND 7, 2Q' 8, 2Q 9, 2PRE 10, 2CLK 11, 2D 12, 2CLR 13,
    VCC 14). Function table 7-1; PRE and CLR both low give Q = Q' = H.

    Timing is read at the supply each event sees (``VCC`` pin voltage; ``vcc`` before the
    operating point), linear between the 3.3 V and 5 V columns. A D change less than ``t_su``
    before a clock edge is late; the datasheet does not say what Q does then, so ``late`` picks:
    "unknown" (Q goes to X until a clock edge takes a good D), "old" (the earlier D) or "new"
    (the late D). A counter that feeds itself stays unknown once it has gone unknown. Each
    violation, a clock above f_max and a pulse below t_w is listed by :meth:`problems`. Outputs are logic levels; drive
    strength and supply current are not modelled."""

    category = "ic"

    CLR1 = Digital(number="1")
    D1 = Digital(number="2")
    CLK1 = Digital(number="3")
    PRE1 = Digital(number="4")
    Q1 = Digital(out=True, number="5")
    QN1 = Digital(out=True, number="6")
    GND = Analog(number="7")
    QN2 = Digital(out=True, number="8")
    Q2 = Digital(out=True, number="9")
    PRE2 = Digital(number="10")
    CLK2 = Digital(number="11")
    D2 = Digital(number="12")
    CLR2 = Digital(number="13")
    VCC = Analog(number="14")

    vcc = Param(5.0, "V", "supply assumed until the operating point gives the VCC pin's")
    f_max_33 = Param(95e6, "Hz", "f_max at 3.3 V +/-0.3 V, SN74 min over -40..85 C (SCAS521H 5.5, 5.7)")
    f_max_5 = Param(125e6, "Hz", "f_max at 5 V +/-0.5 V, SN74 min (SCAS521H 5.6, 5.8)")
    t_su_33 = Param(4.5e-9, "s", "setup, data before CLK rise, 3.3 V, SN74 (SCAS521H 5.5)")
    t_su_5 = Param(3e-9, "s", "setup, data before CLK rise, 5 V, SN74 (SCAS521H 5.6)")
    t_h = Param(0.5e-9, "s", "hold, data after CLK rise (SCAS521H 5.5, 5.6)")
    t_w_33 = Param(7e-9, "s", "pulse width CLK high or low, PRE or CLR low, 3.3 V, SN74 (5.5)")
    t_w_5 = Param(5e-9, "s", "pulse width, 5 V, SN74 (SCAS521H 5.6)")
    t_pd_33 = Param(8e-9, "s", "CLK to Q, 3.3 V, 25 C typ (SCAS521H 5.7)")
    t_pd_5 = Param(6e-9, "s", "CLK to Q, 5 V, 25 C typ (SCAS521H 5.8)")
    t_pd_pc_33 = Param(9.25e-9, "s", "PRE or CLR to Q, 3.3 V, 25 C typ, mean of tPLH 8 and tPHL "
                       "10.5 ns (SCAS521H 5.7)")
    t_pd_pc_5 = Param(7e-9, "s", "PRE or CLR to Q, 5 V, 25 C typ, mean of 6 and 8 ns (5.8)")
    vcc_min = Param(2.0, "V", "recommended VCC min (SCAS521H 5.2)")
    vcc_max = Param(6.0, "V", "recommended VCC max (SCAS521H 5.2)")
    init = Param((0, 0), "", "Q of each flip-flop at power-up (the datasheet gives none)")
    late = Param("unknown", "", "what Q takes when D changes inside t_su: unknown, old or new")

    UNITS = ("1", "2")
    LATE: ClassVar[dict] = {"unknown": "Q is unknown", "old": "the earlier D is kept",
                            "new": "the late D is taken"}

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        if self.late not in self.LATE:
            raise ValueError(f"{name}: late is {self.late!r}, not one of {', '.join(self.LATE)}")
        self.state = {}
        self.log: list[tuple[float, str, str]] = []  # (t, unit, problem)
        self.edges: dict[str, list[float]] = {u: [] for u in self.UNITS}

    def supply(self) -> float:
        v = self.voltage(self.VCC)
        return float(self.vcc) if v is None else v

    def timing(self, what: str, vcc: float | None = None) -> float:
        """A supply-dependent figure (``t_su``, ``t_w``, ``t_pd``, ``t_pd_pc``) at ``vcc``, or at
        the supply the part sees now."""
        p = self._params
        v = self.supply() if vcc is None else vcc
        return at_vcc(v, 3.3, p[what + "_33"], 5.0, p[what + "_5"])

    def f_max(self, vcc: float | None = None) -> float:
        v = self.supply() if vcc is None else vcc
        return at_vcc(v, 3.3, self.f_max_33, 5.0, self.f_max_5)

    def _pin(self, kind, u):
        return self.pin(f"{kind}{u}")

    def _out(self, u, q, after):
        st = self.state[u]
        st["q"] = q
        qn = q if q == "X" else (1 if q == 0 else 0)
        if st["pre"] == 0 and st["clr"] == 0:
            q, qn = 1, 1
        self._pin("Q", u).set(q, after=after)
        self._pin("QN", u).set(qn, after=after)

    def _flag(self, u, text):
        self.log.append((self.now, u, text))

    def handlers(self):
        yield from super().handlers()
        for u in self.UNITS:
            yield f"CLK{u}", lambda lv, t, u=u: self._clk(u, lv, t)
            yield f"D{u}", lambda lv, t, u=u: self._d(u, lv, t)
            yield f"PRE{u}", lambda lv, t, u=u: self._async(u, "pre", lv, t)
            yield f"CLR{u}", lambda lv, t, u=u: self._async(u, "clr", lv, t)

    async def process(self):
        for k, u in enumerate(self.UNITS):
            self.state.setdefault(u, {"d": "X", "d_prev": "X", "d_t": -1.0, "d_known": False, "clk": "X",
                                      "clk_t": -1.0, "pre": 1, "clr": 1, "q": "X",
                                      "low_t": None})
            st = self.state[u]
            for kind in ("pre", "clr"):
                lv = self._pin(kind.upper(), u).value
                if lv in (0, 1):
                    st[kind] = lv
            q = int(self.init[k]) if st["pre"] == 1 and st["clr"] == 1 else (
                1 if st["pre"] == 0 else 0)
            self._out(u, q, 0.0)

    def _st(self, u):
        return self.state.setdefault(u, {"d": "X", "d_prev": "X", "d_t": -1.0, "d_known": False, "clk": "X",
                                         "clk_t": -1.0, "pre": 1, "clr": 1, "q": "X",
                                         "low_t": None})

    def _d(self, u, lv, t):
        st = self._st(u)
        if t - st["clk_t"] < self.t_h and st["clk"] == 1 and st["clk_t"] >= 0:
            self._flag(u, f"D changed {(t - st['clk_t']) * 1e9:.2f} ns after CLK rose "
                          f"(hold {self.t_h * 1e9:g} ns)")
        # the first known level is the one at power-up: not a change to time
        first = not st["d_known"]
        st["d_known"] = st["d_known"] or lv in (0, 1)
        st["d_prev"], st["d"], st["d_t"] = st["d"], lv, (-1.0 if first else t)

    def _clk(self, u, lv, t):
        st = self._st(u)
        prev, st["clk"] = st["clk"], lv
        tw = self.timing("t_w")
        if lv == 1 and prev == 0:
            e = self.edges[u]
            v = self.voltage(self.VCC)
            if not e and v is not None and not (self.vcc_min <= v <= self.vcc_max):
                self._flag(u, f"VCC {v:.2f} V outside {self.vcc_min:g}-{self.vcc_max:g} V")
            if e:
                per = t - e[-1]
                fm = self.f_max()
                if per < 1.0 / fm * (1 - 1e-9):
                    self._flag(u, f"clock {1e-6 / per:.1f} MHz above f_max {fm / 1e6:.1f} MHz "
                                  f"at {self.supply():.2f} V")
            if st["low_t"] is not None and t - st["low_t"] < tw * (1 - 1e-9):
                self._flag(u, f"CLK low {(t - st['low_t']) * 1e9:.2f} ns < t_w {tw * 1e9:.2f} ns")
            e.append(t)
            st["clk_t"] = t
            if st["pre"] != 1 or st["clr"] != 1:
                return
            tsu = self.timing("t_su")
            d = st["d"]
            if t - st["d_t"] < tsu * (1 - 1e-9) and st["d_t"] >= 0:
                self._flag(u, f"D changed {(t - st['d_t']) * 1e9:.2f} ns before CLK rose "
                              f"(setup {tsu * 1e9:.2f} ns): {self.LATE[self.late]}")
                d = {"unknown": "X", "old": st["d_prev"], "new": d}[self.late]
            self._out(u, d if d in (0, 1) else "X", self.timing("t_pd"))
        elif lv == 0 and prev == 1:
            if st["clk_t"] >= 0 and t - st["clk_t"] < tw * (1 - 1e-9):
                self._flag(u, f"CLK high {(t - st['clk_t']) * 1e9:.2f} ns < t_w {tw * 1e9:.2f} ns")
            st["low_t"] = t

    def _async(self, u, kind, lv, t):
        st = self._st(u)
        st[kind] = lv
        if st["pre"] == 0 and st["clr"] == 1:
            self._out(u, 1, self.timing("t_pd_pc"))
        elif st["clr"] == 0 and st["pre"] == 1:
            self._out(u, 0, self.timing("t_pd_pc"))
        elif st["clr"] == 0 and st["pre"] == 0:
            self._out(u, st["q"], self.timing("t_pd_pc"))

    def problems(self) -> list[tuple[float, str, str]]:
        """(time, flip-flop '1' or '2', what) for each timing or supply problem seen."""
        return list(self.log)


class SN74CBT3253(Block):
    """Dual 1-of-4 FET multiplexer/demultiplexer, 16-pin (SCDS123B: 1OE 1, S1 2, 1B4 3, 1B3 4,
    1B2 5, 1B1 6, 1A 7, GND 8, 2A 9, 2B1 10, 2B2 11, 2B3 12, 2B4 13, S0 14, 2OE 15, VCC 16).
    S1 S0 = 00, 01, 10, 11 connect A to B1, B2, B3, B4; OE high opens all four.

    Each path is a switch of ``r_on`` (SCDS123B lists the C variant; same pin-out and table),
    turning over ``t_ramp`` after ``t_sel``; the pins carry their off capacitance. r_on is fixed
    (the datasheet gives it at VCC 4-4.5 V only); a supply outside 4-5.5 V is listed by
    :meth:`problems`, since r_on and the pass range are not specified there."""

    category = "switch"

    OE1 = Digital(number="1")
    S1 = Digital(number="2")
    B4_1 = Analog(number="3")
    B3_1 = Analog(number="4")
    B2_1 = Analog(number="5")
    B1_1 = Analog(number="6")
    A1 = Analog(number="7")
    GND = Analog(number="8")
    A2 = Analog(number="9")
    B1_2 = Analog(number="10")
    B2_2 = Analog(number="11")
    B3_2 = Analog(number="12")
    B4_2 = Analog(number="13")
    S0 = Digital(number="14")
    OE2 = Digital(number="15")
    VCC = Analog(number="16")

    r_on = Param(5.0, "ohm", "on resistance typ, VCC 4.5 V, VI 2.4 V, -15 mA (SCDS123B p.5; "
                 "3 ohm at VI 0)")
    t_sel = Param(3.7e-9, "s", "select to output, middle of 1.5-5.9 ns (SCDS123B p.5, tpd(s))")
    t_ramp = Param(1e-9, "s", "switch turn-on and turn-off ramp (a model choice)")
    c_a = Param(14e-12, "F", "A port off capacitance Cio(OFF) (SCDS123B p.5)")
    c_b = Param(5.5e-12, "F", "B port off capacitance Cio(OFF) (SCDS123B p.5)")
    vcc_min = Param(4.0, "V", "recommended VCC min (SCDS123B p.4)")
    vcc_max = Param(5.5, "V", "recommended VCC max (SCDS123B p.4)")

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        self.log: list[tuple[float, str, str]] = []
        self.sw: dict[str, list] = {}
        self.sel: dict[str, int | None] = {"1": None, "2": None}

    def build(self, b):
        for u in ("1", "2"):
            a = self.pin(f"A{u}")
            self.sw[u] = []
            if a.connected:
                b.capacitor(a, "GND", self.c_a)
            for k in range(1, 5):
                bp = self.pin(f"B{k}_{u}")
                if not bp.connected:
                    self.sw[u].append(None)
                    continue
                b.capacitor(bp, "GND", self.c_b)
                self.sw[u].append(b.switch(a, bp, self.r_on, t_ramp=self.t_ramp)
                                  if a.connected else None)

    def handlers(self):
        yield from super().handlers()
        for p in ("S0", "S1", "OE1", "OE2"):
            yield p, lambda lv, t: self._update()

    async def process(self):
        self._update()

    def _check_vcc(self):
        v = self.voltage(self.VCC)
        if v is None or getattr(self, "_vcc_checked", False):
            return
        self._vcc_checked = True
        if not (self.vcc_min <= v <= self.vcc_max):
            self.log.append((self.now, "", (f"VCC {v:.2f} V outside {self.vcc_min:g}-"
                                          f"{self.vcc_max:g} V: r_on not specified there")))

    def selected(self, u: str) -> int | None:
        """The B path (1-4) unit ``u`` connects now, or None (OE high or a select unknown)."""
        s0, s1, oe = self.S0.value, self.S1.value, self.pin(f"OE{u}").value
        if oe not in (0, 1) or s0 not in (0, 1) or s1 not in (0, 1) or oe == 1:
            return None
        return 1 + s0 + 2 * s1

    def _update(self):
        if self._kernel is None:
            return
        self._check_vcc()
        for u in ("1", "2"):
            new = self.selected(u)
            if new == self.sel[u]:
                continue
            for k, h in enumerate(self.sw.get(u, []), start=1):
                if h is not None:
                    h.set(1 if k == new else 0, after=self.t_sel)
            self.sel[u] = new

    def problems(self) -> list[tuple[float, str, str]]:
        return list(self.log)


# Combinational logic and I2C I/O ---------------------------------------------------------------
class _Logic(Powered, Block):
    """Combinational gates: each output in ``FUNCS`` (output pin -> (inputs, function of their
    levels)) follows its inputs after ``t_pd``; an unknown or floating input gives 'X', and so
    does a supply below ``vcc_min`` (:class:`~quirket.core.block.Powered`). Inputs
    on analog nets are read through ``quirket.library.bridge_analog_inputs`` at the part's
    ``v_ih`` / ``v_il``; outputs into analog loads drive through ``r_oh`` / ``r_ol``."""

    FUNCS: ClassVar[dict] = {}
    out_rail = "VCC"
    out_gnd = "GND"
    t_pd = Param(0.0, "s", "propagation delay")

    def _update(self, t=None):
        for y, (ins, fn) in self.FUNCS.items():
            lv = [self.pin(a).value for a in ins]
            lv = [1 if v in (1, "H") else 0 if v in (0, "L") else None for v in lv]
            self.pin(y).set("X" if None in lv else int(fn(*lv)), after=self.t_pd)

    def handlers(self):
        yield from super().handlers()
        for a in {a for ins, _ in self.FUNCS.values() for a in ins}:
            yield a, lambda level, t: self._update(t)

    async def process(self):
        self._update()


class SN74LVC1G00(_Logic):
    """Single 2-input NAND, SOT-23 / SC70 5-pin (SCES212AC: DBV 1 A, 2 B, 3 GND, 4 Y, 5 VCC).
    At VCC 3 V (data sheet limits): VOH 2.4 V min at -16 mA, VOL 0.4 V max at 16 mA, taken as
    the output resistances; VIH 2.0 V, VIL 0.8 V (VCC 2.7-3.6 V); tpd 0.8-3.8 ns at 3.3 V,
    15 pF, the middle 2.3 ns."""

    category = "ic"
    FUNCS: ClassVar[dict] = {"Y": (("A", "B"), lambda a, b: 1 - (a & b))}
    A = Digital(number="1")
    B = Digital(number="2")
    GND = Analog(number="3")
    Y = Digital(out=True, number="4")
    VCC = Analog(number="5")
    t_pd = Param(2.3e-9, "s", "tpd at 3.3 V, middle of 0.8-3.8 ns (SCES212AC, switching characteristics)")
    r_oh = Param(37.5, "ohm", "(VCC - VOH) / IOH: 0.6 V at -16 mA, VCC 3 V (SCES212AC, electrical characteristics)")
    r_ol = Param(25.0, "ohm", "VOL / IOL: 0.4 V at 16 mA, VCC 3 V (SCES212AC, electrical characteristics)")
    v_ih = Param(2.0, "V", "VIH, VCC 2.7-3.6 V (SCES212AC, recommended operating conditions)")
    v_il = Param(0.8, "V", "VIL, VCC 2.7-3.6 V (SCES212AC, recommended operating conditions)")
    vcc_min = Param(1.65, "V", "VCC min, operating 1.65-5.5 V (SCES212AC, recommended "
                    "operating conditions)")


class PCA9554A(Block):
    """PCA9554A 8-bit I2C I/O expander, TSSOP-16 PW pins (SCPS127F: 1 A0, 2 A1, 3 A2, 4-7 P0-P3,
    8 GND, 9-12 P4-P7, 13 INT, 14 SCL, 15 SDA, 16 VCC).

    Address 0111 A2 A1 A0 (0x38-0x3F). Registers (SCPS127F register map): 0 input (read only), 1 output (POR
    0xFF), 2 polarity inversion (POR 0x00), 3 configuration (POR 0xFF, all inputs). A write
    sets the command byte, then each data byte goes to that register (no auto-increment); a
    read returns the register the command byte names. An output changes ``t_pv`` after the
    ACK of its data byte. A pin set as an input is pulled up by the internal 100 kohm, a weak
    high (on an analog net the pull-up is not drawn: the pin is high impedance there).
    INT (pin 13) is not modelled.
    """

    category = "ic"

    A0 = Digital(number="1")
    A1 = Digital(number="2")
    A2 = Digital(number="3")
    P0 = Digital(out=True, number="4")
    P1 = Digital(out=True, number="5")
    P2 = Digital(out=True, number="6")
    P3 = Digital(out=True, number="7")
    GND = Analog(number="8")
    P4 = Digital(out=True, number="9")
    P5 = Digital(out=True, number="10")
    P6 = Digital(out=True, number="11")
    P7 = Digital(out=True, number="12")
    INT = Digital(open_drain=True, number="13")
    SCL = Digital(number="14")
    SDA = Digital(open_drain=True, number="15")
    VCC = Analog(number="16")
    out_rail = "VCC"
    out_gnd = "GND"

    t_pv = Param(350e-9, "s", "output data valid after ACK, max (SCPS127F, I2C timing)")
    r_pullup = Param(100e3, "ohm", "input-pin pull-up, nominal (SCPS127F, detailed description)")
    r_oh = Param(50.0, "ohm", "(VCC - VOH) / IOH: 0.4 V at -8 mA, VCC 3 V (SCPS127F, electrical characteristics)")
    r_ol = Param(62.5, "ohm", "VOL / IOL: 0.5 V at 8 mA, VCC 3 V (SCPS127F, electrical characteristics)")
    v_ih = Param(0.7 * 3.3, "V", "SCL / SDA VIH 0.7 VCC at 3.3 V (SCPS127F, electrical characteristics)")
    v_il = Param(0.3 * 3.3, "V", "SCL / SDA VIL 0.3 VCC at 3.3 V (SCPS127F, electrical characteristics)")

    def _addr(self):
        a = 0
        for k, p in enumerate((self.A0, self.A1, self.A2)):
            if p.connected and p.value in (1, "H"):
                a |= 1 << k
        return 0x38 | a

    def _drive(self, after):
        for k in range(8):
            pin = self.pin(f"P{k}")
            if (self.regs[3] >> k) & 1:
                pin.set("H", after=after, r=float(self.r_pullup))
            else:
                pin.set((self.regs[1] >> k) & 1, after=after)

    def inputs(self) -> int:
        v = 0
        for k in range(8):
            pin = self.pin(f"P{k}")
            if not pin.connected:  # an open pin reads its pull-up, or its output
                hi = (self.regs[3] >> k) & 1 or (self.regs[1] >> k) & 1
            else:
                hi = pin.value in (1, "H")
            if hi:
                v |= 1 << k
        return v ^ self.regs[2]

    async def process(self):
        self.regs = bytearray([0x00, 0xFF, 0x00, 0xFF])
        self.cmd = 0
        self.writes: list[tuple[float, int, int]] = []
        self._drive(0.0)

        def on_write(byte, index, t):
            if index == 0:
                self.cmd = byte & 3
                return True
            if self.cmd:
                self.regs[self.cmd] = byte
                self.writes.append((t, self.cmd, byte))
                self._drive(float(self.t_pv))
            return True

        def on_read(index, t):
            return self.inputs() if self.cmd == 0 else self.regs[self.cmd]

        self.bus = I2CTarget(self, self.SCL, self.SDA, self._addr(), on_write, on_read)
        self.bus.start()


# Amplifiers -----------------------------------------------------------------------------------
from quirket.parts.opamp import DualOpAmp


class LMC6482(DualOpAmp):
    """LMC6482 dual CMOS rail-to-rail op-amp, SOIC-8 / PDIP-8 (SNOS674J). Figures typical at
    25 C, V+ = 15 V unless said: GBW 1.5 MHz; large-signal gain 666 V/mV (sourcing, RL 2 kohm)
    and 75 V/mV sinking: the model takes one a0, the sinking figure (the lower, a model
    choice); swing 0.3 V of either rail (V+ 15 V, RL 2 kohm: 14.7 V high, 0.16 V low; at 5 V,
    RL 2 kohm: 4.9 / 0.1 V), so 0.1 V from each rail is used for light loads; supply 0.65 mA
    per amplifier. Not modelled: slew rate (1.3 V/us typ, 15 V), 50 deg phase margin, the
    output current limit (30 mA at 15 V), input offset (0.11 mV typ), input range beyond the
    rails."""
    confidence = "datasheet typ"

    a0 = Param(75e3, "", "large-signal gain, sinking, RL 2 kohm, V+ 15 V, typ (SNOS674J 5.5)")
    gbw = Param(1.5e6, "Hz", "gain bandwidth, V+ 15 V, typ (SNOS674J 5.6)")
    swing_hi = Param(0.1, "V", "swing high, V+ 5 V, RL 2 kohm to V+/2: 4.9 V typ (SNOS674J 5.6)")
    swing_lo = Param(0.1, "V", "swing low, V+ 5 V, RL 2 kohm to V+/2: 0.1 V typ (SNOS674J 5.6)")
    i_q = Param(0.65e-3, "A", "supply current per amplifier, V+ 15 V, typ (SNOS674J 5.6)")


class LM380(Block):
    """LM380N audio power amplifier, 14-pin PDIP (SNAS546C: 1 bypass, 2 +IN, 6 -IN, 8 VOUT,
    14 V+, 3 4 5 7 10 11 12 GND, 9 and 13 no connection).

    Fixed voltage gain ``gain`` (50 V/V typ, 40-60) from the difference of the two inputs, each
    of which has ``r_in`` (150 kohm typ) to ground; output biased at half the supply (VOUTQ
    9.0 V at VS 18 V: 8-10 V); one pole at ``bw`` (100 kHz at 2 W into 8 ohm); output within
    ``headroom`` of either rail (14 Vp-p into 8 ohm at 18 V: 2 V each side); quiescent current
    7 mA typ. Not modelled: the bypass pin's internal divider (pin 1 is left open inside the
    model: its value is not published), PSRR (38 dB), distortion, the 1.3 A current limit,
    thermal limits."""
    confidence = "datasheet typ"

    category = "amplifier"
    BYPASS = Analog(number="1")
    INP = Analog(number="2")
    GND = Analog(number="3")
    INN = Analog(number="6")
    OUT = Analog(number="8")
    VPOS = Analog(number="14")

    gain = Param(50.0, "", "voltage gain typ (SNAS546C Electrical Characteristics: 40/50/60)")
    r_in = Param(150e3, "ohm", "input resistance typ (SNAS546C)")
    bw = Param(100e3, "Hz", "bandwidth, POUT 2 W, RL 8 ohm, typ (SNAS546C)")
    headroom = Param(2.0, "V", "output swing 14 Vp-p into 8 ohm at VS 18 V, typ (SNAS546C)")
    i_q = Param(7e-3, "A", "quiescent supply current typ (SNAS546C)")

    def build(self, b):
        b.resistor(self.INP, self.GND, float(self.r_in))
        b.resistor(self.INN, self.GND, float(self.r_in))
        mid = b.node("half")
        b.resistor(self.VPOS, mid, 1e6)
        b.resistor(mid, self.GND, 1e6)
        b.amplifier(self.INP, self.INN, mid, self.OUT, float(self.gain), f_pole=float(self.bw),
                    hi=self.VPOS, lo=self.GND, swing_hi=float(self.headroom),
                    swing_lo=float(self.headroom), i_q=float(self.i_q), name=f"{self.name}.A")
