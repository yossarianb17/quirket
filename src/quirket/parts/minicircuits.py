"""Mini-Circuits parts.

GALI-39 (InGaP HBT gain block, DC-7 GHz): the die data sheet GALI-39-D+ REV. OR, M168961,
180731, whose figures are measured on the die in an SOT-89 package (the packaged part's own
sheet was not reachable). Model note: vault/Shared/Models/GALI-39.md.

ADE-1 (level 7 double-balanced mixer, 0.5-500 MHz): Mini-Circuits ADE-1 specification and
typical performance data (catalogue page; conversion loss at LO +4 / +7 / +10 dBm, IF 30 MHz).
Model note: vault/Shared/Models/ADE-1.md.
"""

from __future__ import annotations

import math
from typing import ClassVar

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


# Broadcom (Avago) HSMS-282x typical SPICE parameters, AV02-0533EN (April 14, 2010), Table 1
HSMS282X = {"IS": 2.2e-8, "N": 1.08, "RS": 6.0, "CJO": 0.7e-12, "VJ": 0.65, "M": 0.5, "BV": 15.0,
            "IBV": 1e-4, "EG": 0.69, "XTI": 2}


class ADE1(Block):
    """ADE-1 double-balanced diode-ring mixer, 6-pin (Mini-Circuits: 1 GND, 2 IF, 3 RF, 4 not
    used, 5 GND, 6 LO).

    Built as the classic ring: an LO balun (LO to ground, a centre-tapped secondary with the
    tap grounded), an RF balun whose secondary centre tap is the IF port, and four Schottky
    diodes in a ring between the two secondaries. Mini-Circuits does not publish the diodes or
    transformers inside, so (model choices, stated): the diodes are a generic RF mixer
    Schottky, the HSMS-282x card (:data:`HSMS282X`); the baluns are ideal 1:1:1 transformers
    with magnetising inductance ``l_mag`` on each primary. Validation against the published
    conversion loss (LO +7 dBm, 0.5-40 MHz): ``tests/test_part_types.py``. Not modelled:
    package and winding parasitics (so the upper band edge), transformer core loss.
    Because it is built from diodes, compression, LO drive dependence, isolation from ring
    imbalance (none: the ring is perfectly matched) and intermodulation come from the circuit.
    """
    confidence = "fitted"

    category = "mixer"
    GND = Analog(number="1")
    IF = Analog(number="2")
    RF = Analog(number="3")
    GND2 = Analog(number="5")
    LO = Analog(number="6")

    l_mag = Param(22.67e-6, "H", "balun magnetising inductance (fitted: validation/benches/fit_ade1.py)")
    card = Param(None, "", "ring diode card overrides, {NAME: value}")
    # RS fitted with l_mag to the typical conversion loss (validation/benches/fit_ade1.py,
    # 2026-12-04): 17 ohm in place of the card's 6, standing in for the unpublished quad's and
    # the windings' loss
    DIODE: ClassVar[dict] = {**HSMS282X, "RS": 16.98}

    def build(self, b):
        card = dict(self.DIODE)
        card.update({k.upper(): v for k, v in (self.card or {}).items()})
        a, c = b.node("lo_a"), b.node("lo_b")
        d, e = b.node("rf_a"), b.node("rf_b")
        lm = float(self.l_mag)
        b.inductor(self.LO, self.GND, lm, name=f"{self.name}.Lm_lo")
        b.ideal_transformer([(self.LO, self.GND), (a, "GND"), ("GND", c)], [1, 1, 1],
                            name=f"{self.name}.T_lo")
        b.inductor(self.RF, self.GND, lm, name=f"{self.name}.Lm_rf")
        b.ideal_transformer([(self.RF, self.GND), (d, self.IF), (self.IF, e)], [1, 1, 1],
                            name=f"{self.name}.T_rf")
        for k, (an, ca) in enumerate(((a, d), (d, c), (c, e), (e, a))):
            b.junction_diode(an, ca, name=f"{self.name}.D{k + 1}", **card)
