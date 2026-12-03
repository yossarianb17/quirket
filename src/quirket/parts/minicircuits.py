"""Mini-Circuits parts.

GALI-39 (InGaP HBT gain block, DC-7 GHz): the die data sheet GALI-39-D+ REV. OR, M168961,
180731, whose figures are measured on the die in an SOT-89 package (the packaged part's own
sheet was not reachable). Model note: vault/Shared/Models/GALI-39.md.
"""

from __future__ import annotations

import math

from quirket.core.block import Analog, Block, Param


class GALI39(Block):
    """GALI-39 gain block, SOT-89 (GALI-39-D+ p.2: 1 RF in, 3 RF out and DC in, 2 and 4 ground).

    Linear, broadband: a 50 ohm input to ground and an inverting Thevenin output of
    2 x 10^(gain/20) times the input behind ``z_out``, so S21 = ``gain_db`` between 50 ohm
    ports. The DC side holds pin 3 at Vd = ``vd`` + ``r_d`` (I - ``i_d``) through an internal
    choke; below ``f_split`` the output is the DC side, above it the RF side (a model choice:
    the data sheet gives the DC slope and the RF match, not how one becomes the other).
    Not modelled: compression (P1dB 10.5 dBm at 7 GHz), noise, gain slope with frequency,
    temperature."""

    category = "amplifier"

    IN = Analog(number="1")
    GND = Analog(number="2")
    OUT = Analog(number="3")

    gain_db = Param(20.8, "dB", "gain at 0.1 GHz, 35 mA, 25 C typ (GALI-39-D+ p.3)")
    z_in = Param(50.0, "ohm", "input impedance (input return loss 12.5 dB DC-3 GHz, p.3)")
    z_out = Param(50.0, "ohm", "output impedance (output return loss 14 dB DC-3 GHz, p.3)")
    vd = Param(3.5, "V", "device voltage at i_d, typ (p.3: 3.1 / 3.5 / 3.9 V)")
    i_d = Param(35e-3, "A", "recommended device current (p.3)")
    r_d = Param(2.9, "ohm", "Vd change with current, 2.9 mV/mA at 25 C (p.3)")
    f_split = Param(100e3, "Hz", "below this the output is the DC side (a model choice)")

    def build(self, b):
        b.resistor(self.IN, self.GND, self.z_in)
        a = -2.0 * 10 ** (self.gain_db / 20)
        src, mid, dc = b.node("rf"), b.node("ac"), b.node("dc")
        b.amplifier(self.IN, self.GND, self.GND, src, a)
        b.capacitor(src, mid, 1 / (2 * math.pi * self.f_split * self.z_out))
        b.resistor(mid, self.OUT, self.z_out)
        b.inductor(self.OUT, dc, self.z_out / (2 * math.pi * self.f_split))
        b.resistor(dc, b.node("vd"), self.r_d)
        b.vsource(b.node("vd"), self.GND, self.vd - self.r_d * self.i_d)
