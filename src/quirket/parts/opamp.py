"""General operational amplifier, as a behavioural macro on the core ``Amplifier`` element.

:class:`OpAmp` is one amplifier: open-loop gain ``a0`` with a single pole at ``gbw`` / ``a0``
(so the gain-bandwidth product is the data sheet's), output held ``swing_hi`` / ``swing_lo``
inside its supply pins, output resistance ``r_out`` and supply current ``i_q``. Inputs draw no
current. What it leaves out is stated per part: slew rate, input offset and bias, noise,
common-mode limits, the output's current limit and the second pole (phase margin).

Parts give their data sheet's figures as parameter defaults; :class:`DualOpAmp` places two on
the common SOIC-8 / DIP-8 dual pinout (1 OUTA, 2 -INA, 3 +INA, 4 V-, 5 +INB, 6 -INB, 7 OUTB,
8 V+).
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Param


class OpAmp(Block):
    """One operational amplifier (see the module notes). Pins: INP, INN, OUT, VPOS, VNEG."""

    category = "amplifier"
    INP = Analog()
    INN = Analog()
    OUT = Analog()
    VPOS = Analog()
    VNEG = Analog()

    a0 = Param(1e5, "", "open-loop DC gain (V/V)")
    gbw = Param(1e6, "Hz", "gain-bandwidth product")
    swing_hi = Param(0.1, "V", "output's closest approach to V+")
    swing_lo = Param(0.1, "V", "output's closest approach to V-")
    r_out = Param(0.0, "ohm", "output resistance")
    i_q = Param(0.0, "A", "supply current")

    def build(self, b):
        b.amplifier(self.INP, self.INN, "GND", self.OUT, float(self.a0),
                    f_pole=float(self.gbw) / float(self.a0), r_out=float(self.r_out),
                    hi=self.VPOS, lo=self.VNEG, swing_hi=float(self.swing_hi),
                    swing_lo=float(self.swing_lo), i_q=float(self.i_q), name=f"{self.name}.A")


class DualOpAmp(Block):
    """Two :class:`OpAmp` on the standard dual pinout (module notes); the figures are the
    subclass's parameter defaults."""

    category = "amplifier"
    OUTA = Analog(number="1")
    INNA = Analog(number="2")
    INPA = Analog(number="3")
    VNEG = Analog(number="4")
    INPB = Analog(number="5")
    INNB = Analog(number="6")
    OUTB = Analog(number="7")
    VPOS = Analog(number="8")

    a0 = OpAmp.a0
    gbw = OpAmp.gbw
    swing_hi = OpAmp.swing_hi
    swing_lo = OpAmp.swing_lo
    r_out = OpAmp.r_out
    i_q = OpAmp.i_q

    def build(self, b):
        for u in ("A", "B"):
            out, inn, inp = (self.pin(f"{k}{u}") for k in ("OUT", "INN", "INP"))
            if not out.connected:
                continue
            b.amplifier(inp, inn, "GND", out, float(self.a0),
                        f_pole=float(self.gbw) / float(self.a0), r_out=float(self.r_out),
                        hi=self.VPOS, lo=self.VNEG, swing_hi=float(self.swing_hi),
                        swing_lo=float(self.swing_lo), i_q=float(self.i_q),
                        name=f"{self.name}.{u}")
