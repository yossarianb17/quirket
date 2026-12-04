"""Microne (Nanjing Micro One) regulators.

ME6211 (500 mA low-dropout CMOS LDO): Microne ME6211 datasheet V20. DC model on the
regulator element (see :class:`quirket.parts.diodes.AP1117`); the 70 mA short-circuit
foldback, the current limit and the loop dynamics are not modelled.
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Param


class ME6211(Block):
    """ME6211 fixed LDO, SOT23-3 'M3' pins, A version (1 VSS, 2 VOUT, 3 VIN); ME6211A33
    typical figures."""

    category = "power"
    RAIL_PINS = ("VOUT",)

    VSS = Analog(number="1")
    VOUT = Analog(number="2")
    VIN = Analog(number="3")

    vout = Param(3.3, "V", "output voltage, ME6211A33 (V20: +-1 %)")
    v_drop = Param(0.12, "V", "dropout at 100 mA (V20: 120 mV at 100 mA, 260 mV at 200 mA)")
    r_out = Param(9e-3 / 0.099, "ohm", "load regulation 9 mV over 1-100 mA (V20)")
    i_q = Param(30e-6, "A", "quiescent current typ (V20)")

    def build(self, b):
        b.regulator(self.VIN, self.VOUT, self.VSS, self.vout, self.v_drop, self.r_out, self.i_q)


def me6211_fixed(vout: float):
    def make(ref, pins, **kw):
        kw.setdefault("vout", vout)
        return [ME6211(ref, VSS=pins.get("1"), VOUT=pins.get("2"), VIN=pins.get("3"), **kw)]
    return make
