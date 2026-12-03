"""Diodes Incorporated parts.

AP1117 (1 A low-dropout positive regulator): datasheet DS31009 Rev. 24-3, March 2015. Model
note: vault/Shared/Models/AP1117.md. The part is marked "not recommended for new design" (use
AZ1117C/E) in that revision.

AP2120 (150 mA low-noise LDO): datasheet DS41206 Rev. 4-2, June 2019 (not recommended for new
design; end of life by PCN-2740). Model note: vault/Shared/Models/AP2120.md.
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Param


class AP1117(Block):
    """AP1117 fixed-output regulator, SOT-223 pins (1 GND/ADJ, 2 VOUT and tab, 3 VIN).

    DC model: VOUT = min(vout, VIN - v_drop) less ``r_out`` times the load current, which is
    drawn from VIN, plus ``i_q`` from VIN to GND. Typical values; no dynamics (the loop's
    transient response and the output capacitor's ESR window are not modelled)."""

    category = "power"
    RAIL_PINS = ("VOUT",)  # its net is a supply rail (pull-ups and tied inputs on it)

    GND = Analog(number="1")
    VOUT = Analog(number="2")
    VIN = Analog(number="3")

    vout = Param(3.3, "V", "output voltage, AP1117-33 typ (DS31009 p.3: 3.235 / 3.300 / 3.365 V)")
    v_drop = Param(1.2, "V", "dropout, typ at 800 mA (DS31009 p.4: max 1.3 V; 1.3 / 1.4 V at 1 A)")
    r_out = Param(0.026, "ohm", "load regulation, AP1117-33 typ 26 mV over 0-1 A at VIN 5 V "
                  "(DS31009 p.3; max 33 mV)")
    i_q = Param(5e-3, "A", "ground current, taken as the minimum load current typ (DS31009 "
                "p.4, note 7: typ 5 mA, max 10 mA)")

    def build(self, b):
        b.regulator(self.VIN, self.VOUT, self.GND, self.vout, self.v_drop, self.r_out, self.i_q)


def ap1117_fixed(vout: float):
    """Library maker for AP1117-xx: SOT-223 pin numbers, ``vout`` set from the suffix."""

    def make(ref, pins, **kw):
        kw.setdefault("vout", vout)
        return [AP1117(ref, GND=pins.get("1"), VOUT=pins.get("2"), VIN=pins.get("3"), **kw)]

    return make


class AP2120(Block):
    """AP2120 fixed-output LDO, SOT-23 'N' pins (DS41206 p.2: 1 GND, 2 VOUT, 3 VIN).

    The same DC regulator element as :class:`AP1117`, with AP2120-2.5 typical figures."""

    category = "power"
    RAIL_PINS = ("VOUT",)

    GND = Analog(number="1")
    VOUT = Analog(number="2")
    VIN = Analog(number="3")

    vout = Param(2.5, "V", "output voltage, AP2120-2.5 typ (DS41206 p.8: 2.45 / 2.50 / 2.55 V)")
    v_drop = Param(0.2, "V", "dropout typ at 100 mA (DS41206 p.8: 20 mV at 10 mA, 300 mV at "
                   "150 mA)")
    r_out = Param(0.15, "ohm", "load regulation typ 12 mV over 1-80 mA (DS41206 p.8)")
    i_q = Param(25e-6, "A", "quiescent current typ at VIN 3.5 V, no load (DS41206 p.8)")

    def build(self, b):
        b.regulator(self.VIN, self.VOUT, self.GND, self.vout, self.v_drop, self.r_out, self.i_q)


def ap2120_fixed(vout: float):
    """Library maker for AP2120N-x.x (SOT-23): ``vout`` from the suffix."""

    def make(ref, pins, **kw):
        kw.setdefault("vout", vout)
        return [AP2120(ref, GND=pins.get("1"), VOUT=pins.get("2"), VIN=pins.get("3"), **kw)]

    return make
