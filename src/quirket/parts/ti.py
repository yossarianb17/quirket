"""Texas Instruments RS-422 line driver and receiver models (one channel and quad packages).

AM26C31: TI SLLS103P (revised March 2024). AM26C32: TI SLLS104M (revised October 2023).
Model notes and fits: vault/Shared/Models/AM26C31.md, vault/Shared/Models/AM26C32.md.
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Digital, Param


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
