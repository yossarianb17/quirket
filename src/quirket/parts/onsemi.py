"""onsemi linear regulators.

NCP1117 (1 A LDO): onsemi NCP1117/D Rev. 30 (February 2021). MC78M00 series (500 mA
three-terminal regulators): onsemi MC78M00/D Rev. 7 (April 2000). Discrete transistors from
onsemi are in :mod:`quirket.parts.discretes`.

Both are DC models on the regulator element (see :class:`quirket.parts.diodes.AP1117`):
VOUT = min(vout, VIN - v_drop) less ``r_out`` times the load current, plus ``i_q`` to ground;
no loop dynamics, current limit or thermal shutdown.
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Param


class NCP1117(Block):
    """NCP1117 fixed-output LDO, SOT-223 pins (1 GND/ADJ, 2 OUT and tab, 3 IN); NCP1117-5.0
    typical figures."""

    category = "power"
    RAIL_PINS = ("OUT",)

    GND = Analog(number="1")
    OUT = Analog(number="2")
    IN = Analog(number="3")

    vout = Param(5.0, "V", "output voltage, NCP1117-5.0 (NCP1117/D: 4.95 / 5.00 / 5.05 V)")
    v_drop = Param(0.95, "V", "dropout typ at 100 mA (NCP1117/D: 0.95 V typ)")
    r_out = Param(6.7e-3 / 0.8, "ohm", "load regulation 6.7 mV typ over 0-800 mA (NCP1117/D)")
    i_q = Param(6e-3, "A", "quiescent current typ (NCP1117/D: 6 mA typ, 10 mA max)")

    def build(self, b):
        b.regulator(self.IN, self.OUT, self.GND, self.vout, self.v_drop, self.r_out, self.i_q)


class MC78M00(Block):
    """MC78M00 series positive regulator, DPAK pins (1 IN, 2 GND and tab, 3 OUT); MC78M08C
    typical figures."""

    category = "power"
    RAIL_PINS = ("OUT",)

    IN = Analog(number="1")
    GND = Analog(number="2")
    OUT = Analog(number="3")

    vout = Param(8.0, "V", "output voltage, MC78M08C (MC78M00/D: 7.70 / 8.0 / 8.30 V)")
    v_drop = Param(2.0, "V", "dropout typ (MC78M00/D: 2.0 V)")
    r_out = Param(25e-3 / 0.495, "ohm", "load regulation 25 mV typ over 5-500 mA (MC78M00/D)")
    i_q = Param(3.2e-3, "A", "quiescent (bias) current typ (MC78M00/D)")

    def build(self, b):
        b.regulator(self.IN, self.OUT, self.GND, self.vout, self.v_drop, self.r_out, self.i_q)


def ncp1117_fixed(vout: float):
    def make(ref, pins, **kw):
        kw.setdefault("vout", vout)
        return [NCP1117(ref, GND=pins.get("1"), OUT=pins.get("2"), IN=pins.get("3"), **kw)]
    return make


def mc78m_fixed(vout: float):
    def make(ref, pins, **kw):
        kw.setdefault("vout", vout)
        return [MC78M00(ref, IN=pins.get("1"), GND=pins.get("2"), OUT=pins.get("3"), **kw)]
    return make
