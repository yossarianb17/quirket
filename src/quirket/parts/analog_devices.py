"""Analog Devices parts.

AD8226 (rail-to-rail output instrumentation amplifier): data sheet Rev. D (10/2019). Model note:
vault/Shared/Models/AD8226.md.
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Param


class AD8226(Block):
    """AD8226 instrumentation amplifier, SOIC-8 / MSOP-8 (Rev. D Table 6: -IN 1, RG 2, RG 3,
    +IN 4, -VS 5, REF 6, VOUT 7, +VS 8).

    The classic three-amplifier structure, so the gain follows the board's own RG part: two
    input amplifiers each hold an RG pin at its input and drive ``r_f`` (24.7 kohm, half of the
    49.4 kohm in G = 1 + 49.4k/RG) to an internal node; a difference stage gives VOUT = REF +
    (difference of those nodes). The input amplifiers have open-loop gain ``a0`` and one pole at
    ``gbw`` / ``a0``, so the -3 dB bandwidth falls with gain as Table 2 lists it; their outputs
    stay within ``vin_hi`` / ``vin_lo`` of the rails (the input range of Table 3), VOUT within
    ``swing``. Not modelled: gain error, offset, noise, CMRR, bias currents, the REF pin's
    100 kohm, slew rate (0.6 V/us)."""

    category = "amplifier"

    INN = Analog(number="1")
    RG1 = Analog(number="2")
    RG2 = Analog(number="3")
    INP = Analog(number="4")
    VNEG = Analog(number="5")
    REF = Analog(number="6")
    OUT = Analog(number="7")
    VPOS = Analog(number="8")

    r_f = Param(24.7e3, "ohm", "internal feedback resistor, half of 49.4 kohm (Rev. D p.19)")
    gbw = Param(1.8e6, "Hz", "input stage gain-bandwidth: G x f-3dB is 1.5 MHz at G=1, 1.6 MHz "
                "at 10, 2 MHz at 100 and 1000 (Table 2 p.3); the mean of the three above 1")
    a0 = Param(1e5, "", "input stage open-loop gain (a model choice, large; not in the data sheet)")
    vin_hi = Param(0.7, "V", "input stage limit below +VS: input range to +VS - 0.7 V, 25 C, "
                   "single supply (Table 3 p.6)")
    vin_lo = Param(-0.1, "V", "input stage limit above -VS: to -VS - 0.1 V (Table 3 p.6)")
    swing = Param(0.1, "V", "output swing from either rail, RL 10 kohm (Table 3 p.6)")
    i_q = Param(350e-6, "A", "quiescent current typ, 25 C (Table 2 p.4)")

    def build(self, b):
        n1, n2 = b.node("o1"), b.node("o2")
        for inp, rg, out in ((self.INN, self.RG1, n1), (self.INP, self.RG2, n2)):
            b.amplifier(inp, rg, "GND", out, self.a0, f_pole=self.gbw / self.a0,
                        hi=self.VPOS, lo=self.VNEG, swing_hi=self.vin_hi,
                        swing_lo=self.vin_lo)
            b.resistor(out, rg, self.r_f)
        b.amplifier(n2, n1, self.REF, self.OUT, 1.0, hi=self.VPOS, lo=self.VNEG,
                    swing_hi=self.swing, swing_lo=self.swing, i_q=self.i_q)
