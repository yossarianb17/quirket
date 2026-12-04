"""Discrete transistors, as SPICE model cards on quirket.core.devices (model notes:
vault/Shared/Models/<part>.md).

Bipolar parts use the vendor's own Gummel-Poon card. MOSFETs have no vendor card at hand, so a
level-1 card is fitted to the data sheet's typical points; each block's docstring says which
points and where the fit stops holding.

Sources:
- MMBT3904: Fairchild 2N3904/MMBT3904 data sheet ("Process 23") SPICE model; limits from onsemi
  MMBT3904TT1/D Rev. 7 (Oct 2024). SOT-23: 1 B, 2 E, 3 C.
- MMBT3906: Fairchild 2N3906/MMBT3906 data sheet (1997) SPICE model. SOT-23: 1 B, 2 E, 3 C.
- 2SC3357 (= CEL NE85634, SOT-89): Gummel-Poon card of the NE856 series die (CEL NE856 series
  data sheet, published 2005-06-28, "Q1" model common to the series); figures from Renesas
  PU10211EJ01V0DS (Jan 2003). SOT-89: 1 B, 2 C, 3 E (2SC3357 sheet Rev:2022A2).
- BSS138: onsemi BSS138L/D Rev. 2 (Sept 2023). SOT-23: 1 G, 2 S, 3 D.
- Si2369DS: Vishay 62865, S13-1663-Rev. A (29-Jul-13). SOT-23: 1 G, 2 S, 3 D.
- MMBFJ310: onsemi MMBFJ309LT1/D Rev. 7 (October 2013). SOT-23: 1 D, 2 S, 3 G.
- BAT54: Diodes Incorporated (Zetex) BAT54 SPICE model v1.0 (25/04/00, diodes.com); limits
  DS11005 Rev. 30-2. SOT-23: 1 A, 3 K.
"""

from __future__ import annotations

from typing import ClassVar

from quirket.core.block import Analog, Block, Param


class _BJT(Block):
    category = "transistor"
    polarity = 1
    CARD: ClassVar[dict] = {}

    card = Param(None, "", "model card overrides, {NAME: value}")

    def build(self, b):
        card = dict(self.CARD)
        card.update({k.upper(): v for k, v in (self.card or {}).items()})
        self.q = b.bjt(self.C, self.B, self.E, polarity=self.polarity, name=f"{self.name}.Q",
                       **card)


class _MOS(Block):
    category = "transistor"
    polarity = 1
    CARD: ClassVar[dict] = {}

    card = Param(None, "", "model card overrides, {NAME: value}")

    def build(self, b):
        card = dict(self.CARD)
        card.update({k.upper(): v for k, v in (self.card or {}).items()})
        self.m = b.mosfet(self.D, self.G, self.S, polarity=self.polarity, name=f"{self.name}.M",
                          **card)


class MMBT3904(_BJT):
    """NPN general purpose, SOT-23. Fairchild Process 23 card (temperature terms XTI, EG, XTB
    have no effect at 27 C). Data sheet limits: hFE min 100 at 10 mA, fT min 300 MHz, Cobo max
    4 pF."""

    B = Analog(number="1")
    E = Analog(number="2")
    C = Analog(number="3")
    CARD: ClassVar[dict] = {"IS": 6.734e-15, "XTI": 3, "EG": 1.11, "VAF": 74.03, "BF": 416.4, "NE": 1.259, "ISE": 6.734e-15,
                "IKF": 66.78e-3, "XTB": 1.5, "BR": 0.7371, "NC": 2, "ISC": 0, "IKR": 0, "RC": 1, "CJC": 3.638e-12,
                "MJC": 0.3085, "VJC": 0.75, "FC": 0.5, "CJE": 4.493e-12, "MJE": 0.2593, "VJE": 0.75, "TR": 239.5e-9,
                "TF": 301.2e-12, "ITF": 0.4, "VTF": 4, "XTF": 2, "RB": 10}


class MMBT3906(_BJT):
    """PNP general purpose, SOT-23. Fairchild 2N3906 card. Limits: hFE min 100 at 10 mA, fT min
    250 MHz, Cobo max 4.5 pF."""

    polarity = -1
    B = Analog(number="1")
    E = Analog(number="2")
    C = Analog(number="3")
    CARD: ClassVar[dict] = {"IS": 1.41e-15, "XTI": 3, "EG": 1.11, "VAF": 18.7, "BF": 180.7, "NE": 1.5, "ISE": 0, "IKF": 80e-3,
                "XTB": 1.5, "BR": 4.977, "NC": 2, "ISC": 0, "IKR": 0, "RC": 2.5, "CJC": 9.728e-12, "MJC": 0.5776,
                "VJC": 0.75, "FC": 0.5, "CJE": 8.063e-12, "MJE": 0.3677, "VJE": 0.75, "TR": 33.42e-9,
                "TF": 179.3e-12, "ITF": 0.4, "VTF": 4, "XTF": 6, "RB": 10}


class NE85634(_BJT):
    """2SC3357 / NE85634 NPN RF transistor, SOT-89 (1 B, 2 C, 3 E).

    The NE856 series die card (CEL), except RBM 3.6 / IRB 1.96e-4 (current-dependent base
    resistance, not modelled: RB is held at 4.16 ohm, its low-current value) and the package
    parasitics, which CEL gives per package but not for SOT-89 (left out). Data sheet figures
    to compare: hFE 50-250 (120 typ) and fT 6.5 GHz typ at VCE 10 V, IC 20 mA; Cre 0.65 pF typ.
    """

    B = Analog(number="1")
    C = Analog(number="2")
    E = Analog(number="3")
    CARD: ClassVar[dict] = {"IS": 6e-16, "BF": 120, "NF": 0.98, "VAF": 10, "IKF": 0.08, "ISE": 3.2e-15, "NE": 1.93, "BR": 12,
                "NR": 0.991, "VAR": 3.9, "IKR": 0.17, "ISC": 0, "NC": 2, "RE": 0.38, "RB": 4.16, "RC": 2,
                "CJE": 2.8e-12, "VJE": 1.3, "MJE": 0.5, "CJC": 1.1e-12, "VJC": 0.7, "MJC": 0.55, "XCJC": 0.3,
                "CJS": 0, "FC": 0.5, "TF": 10e-12, "XTF": 6, "VTF": 10, "ITF": 0.2, "PTF": 0, "TR": 1e-9, "EG": 1.11,
                "XTB": 0, "XTI": 3}


class BSS138(_MOS):
    """N-channel logic-level MOSFET, SOT-23 (1 G, 2 S, 3 D). Level-1 fit to BSS138L/D Rev. 2
    typical points: VGS(th) 1.25 V at 1 mA, RDS(on) 2.78 ohm at VGS 5 V and 3.78 ohm at 2.75 V
    (0.2 A) give VTO 1.183 V, KP 0.444 A/V^2 and RD 2.18 ohm; capacitances from Ciss 12.2,
    Crss 1.43, Coss 3.04 pF at VDS 25 V, held constant (their voltage dependence is not given
    as figures); RG 26.6 ohm typ; body diode from VSD 0.93 V typ at 115 mA. The fit holds for
    ID up to 0.2 A: it over-states ID(on) at VGS 10 V (about 2 A against 0.67 A typ)."""

    G = Analog(number="1")
    S = Analog(number="2")
    D = Analog(number="3")
    CARD: ClassVar[dict] = {"VTO": 1.183, "KP": 0.4445, "LAMBDA": 0.0, "RD": 2.181, "RG": 26.6, "CGSO": 10.77e-12,
                "CGDO": 1.43e-12, "CBD": 1.61e-12, "MJ": 0.0, "IS": 2.7e-17}


class SI2369DS(_MOS):
    """P-channel 30 V MOSFET, SOT-23 (1 G, 2 S, 3 D). Level-1 fit to Vishay 62865 Rev. A typical
    points: VGS(th) has no typical value (-1.2 to -2.5 V), so VTO is the mid-range -1.85 V
    (flagged); RDS(on) 24 mohm at -10 V and 33 mohm at -4.5 V then give KP 28.3 A/V^2 and
    RD 19.7 mohm. Capacitances from Ciss 1295, Crss 130, Coss 150 pF at VDS -15 V, held
    constant; RG 7.7 ohm typ; body diode from VSD 0.8 V typ at 4.3 A."""

    polarity = -1
    G = Analog(number="1")
    S = Analog(number="2")
    D = Analog(number="3")
    CARD: ClassVar[dict] = {"VTO": -1.85, "KP": 28.3, "LAMBDA": 0.0, "RD": 0.0197, "RG": 7.7, "CGSO": 1165e-12,
                "CGDO": 130e-12, "CBD": 20e-12, "MJ": 0.0, "IS": 1.6e-13}


class _JFET(Block):
    category = "transistor"
    polarity = 1
    CARD: ClassVar[dict] = {}

    card = Param(None, "", "model card overrides, {NAME: value}")

    def build(self, b):
        card = dict(self.CARD)
        card.update({k.upper(): v for k, v in (self.card or {}).items()})
        self.j = b.jfet(self.D, self.G, self.S, polarity=self.polarity, name=f"{self.name}.J",
                        **card)


# J310 square-law points inside every limit of MMBFJ309LT1/D Rev. 7 (IDSS 24-60 mA, VGS(off)
# -2 to -6.5 V, |Yfs| 8-18 mS at 10 mA): the sheet gives no typical values
J310_CORNERS = {
    "typ": (38e-3, -3.25),   # IDSS the geometric mean of 24 and 60 mA; |Yfs| 12 mS at 10 mA
    "low": (24e-3, -2.0),    # IDSS min, VGS(off) at its least negative: |Yfs| 15.5 mS
    "high": (60e-3, -6.1),   # IDSS max; VGS(off) where |Yfs| is its 8 mS minimum
}


class MMBFJ310(_JFET):
    """N-channel JFET (VHF/UHF amplifier), SOT-23 (1 D, 2 S, 3 G). MMBFJ309LT1/D Rev. 7 gives
    limits only (IDSS 24-60 mA, VGS(off) -2 to -6.5 V, |Yfs| 8-18 mS at 10 mA, Ciss 5 pF max,
    Crss 2.5 pF max at VGS -10 V). ``corner`` picks a level-1 card from
    :data:`J310_CORNERS` (BETA = IDSS / VTO^2): ``typ`` (the middle of the ranges), ``low``
    or ``high``; a test that depends on the JFET reports all three. Capacitances are the
    maxima, scaled to zero bias with PB 1 V, M 0.5 (CGD 2.5 pF and CGS 2.5 pF at -10 V give
    8.3 pF each at 0 V). LAMBDA 0 (no output conductance figure); IS 1e-14 A (the gate's
    forward current is not specified)."""
    confidence = "corners"

    D = Analog(number="1")
    S = Analog(number="2")
    G = Analog(number="3")
    corner = Param("typ", "", "typ, low or high (see J310_CORNERS)")

    def build(self, b):
        idss, vto = J310_CORNERS[str(self.corner)]
        c0 = 2.5e-12 * (1 + 10 / 1.0) ** 0.5
        self.CARD = {"VTO": vto, "BETA": idss / vto**2, "LAMBDA": 0.0, "CGS": c0, "CGD": c0,
                     "PB": 1.0, "M": 0.5, "IS": 1e-14}
        super().build(b)


class BAT54(Block):
    """Schottky diode, SOT-23 (1 anode, 3 cathode; 2 not connected). The maker's SPICE model
    (Zetex BAT54 v1.0, 25/04/00, from diodes.com) as given: IS 649 nA, N 1.04, RS 2.09 ohm,
    IKF 20 mA, CJO 12.4 pF, M 0.381, VJ 0.391 V, BV 50 V, IBV 100 uA, ISR 431 nA, NR 4.99
    (XTI, EG: no effect at 27 C). Data sheet DS11005 Rev. 30-2 maxima to compare: VF 320 mV at
    1 mA, 400 mV at 10 mA, 800 mV at 100 mA; CT 10 pF at 1 V; trr 5 ns (no TT in the card)."""
    confidence = "maker model"

    category = "diode"
    A = Analog(number="1")
    K = Analog(number="3")
    CARD: ClassVar[dict] = {"IS": 649e-9, "N": 1.04, "RS": 2.09, "IKF": 20e-3, "XTI": 2, "EG": 0.58,
                            "CJO": 12.4e-12, "M": 0.381, "VJ": 0.391, "BV": 50, "IBV": 100e-6,
                            "ISR": 431e-9, "NR": 4.99}

    card = Param(None, "", "model card overrides, {NAME: value}")

    def build(self, b):
        card = dict(self.CARD)
        card.update({k.upper(): v for k, v in (self.card or {}).items()})
        self.d = b.junction_diode(self.A, self.K, name=f"{self.name}.D", **card)
