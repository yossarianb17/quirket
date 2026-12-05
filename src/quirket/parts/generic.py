"""Generic part types for the power entry and the protection on a board: :class:`LDO`,
:class:`TVS` and :class:`ESD`, defined by the figures every data sheet of the kind gives.

Like the converters (:mod:`quirket.parts.converters`), these are types to build a part on: a
project or a catalog part fills the figures from its data sheet (citing its revision) and keeps
the defaults' meaning. Each states its spread the way the other part types do: ``corner`` is
``"typ"``, ``"low"`` or ``"high"`` and picks the data sheet's minimum, typical or maximum
figures (which ones, per type, below), and the confidence is ``"corners"``: a test that depends
on the part reports a result per corner.

LDO (linear regulator, the :class:`~quirket.core.elements.Regulator` element): VOUT =
min(vout, VIN - dropout) less ``r_out`` times the load current, drawn from VIN, plus ``i_q``
from VIN to GND. EN (optional; unconnected: always on) turns it on above ``v_en_on`` and off
below ``v_en_off``; off is a high-impedance output. ``en_pull`` adds the data sheet's internal
pull-up (to VIN) or pull-down on EN. ``i_limit`` (optional) holds the output current there.
Corners: ``low`` is VOUT at its minimum (``vout`` x (1 - ``vout_tol``)) with the maximum
dropout; ``high`` is VOUT at its maximum with the typical dropout; both draw the maximum
``i_q_max``. Not modelled: the loop's transient response, PSRR, the output capacitor's ESR
window, noise, thermal shutdown, soft start.

TVS (transient voltage suppressor, unidirectional or bidirectional): a SPICE junction diode
(:class:`~quirket.core.devices.JunctionDiode`) whose breakdown is fitted to the data sheet:
BV and IBV put the breakdown voltage ``v_br`` at the test current ``i_t``, and RS puts the
maximum clamping voltage ``v_c`` at the peak pulse current ``i_pp``; CJO is ``c_j``. A
bidirectional part is two such junctions in anti-series, each breaking down at ``v_br`` less
the other's forward drop at ``i_t``. Corners: ``low`` breaks down at ``v_br_min`` and leaks the
maximum reverse current ``i_r`` at ``v_rwm`` (a parallel resistance); ``high`` breaks down at
``v_br_max``; ``typ`` at ``v_br`` (the middle of the two when no typical is given). The sheet's
``v_c`` is met at ``high``; the other corners clamp at ``v_c`` scaled by their breakdown over
``v_br_max`` (an assumption: sheets give the maximum only). Capacitance
is ``c_j`` at every corner, ``c_j_max`` at ``high``. Not modelled: the pulse's heating, the
clamp's overshoot (package inductance: give it as copper or a part).

ESD (protection on a signal line): IO to GND as a low-capacitance clamp (bidirectional by
default, the TVS fit with the ESD part's figures), or, with VCC connected, rail-to-rail steering
diodes (IO to VCC and GND to IO) and the clamp from VCC to GND. ``c_io`` is the line's
capacitance, the figure that matters on a fast or RF line: ``c_io`` at ``typ`` and ``low``,
``c_io_max`` at ``high``.
"""

from __future__ import annotations

import math

from quirket.core.block import Analog, Block, Param
from quirket.core.devices import VT

CORNERS = ("typ", "low", "high")


def _corner(blk) -> str:
    c = str(blk.corner)
    if c not in CORNERS:
        raise ValueError(f"{blk.name}: corner {c!r}; give one of {', '.join(CORNERS)}")
    return c


# LDO -----------------------------------------------------------------------------------------
class LDO(Block):
    """Generic linear regulator (module notes). Pins by SOT-23-5 numbers (1 VIN, 2 GND, 3 EN,
    5 VOUT); a project maps another package with ``pins`` in its ``[blocks]`` entry."""

    category = "power"
    confidence = "corners"
    RAIL_PINS = ("VOUT",)  # its net is a supply rail (pull-ups and tied inputs on it)

    VIN = Analog(number="1")
    GND = Analog(number="2")
    EN = Analog(number="3")
    VOUT = Analog(number="5")

    vout = Param(3.3, "V", "output voltage, typical")
    vout_tol = Param(0.02, "", "output voltage accuracy over line, load and temperature (+-)")
    v_drop = Param(0.3, "V", "dropout at the rated load, typical")
    v_drop_max = Param(None, "V", "dropout at the rated load, maximum (None: 1.5 x typical)")
    r_out = Param(0.0, "ohm", "load regulation: output change per output current")
    i_q = Param(2e-6, "A", "ground (quiescent) current, typical")
    i_q_max = Param(None, "A", "ground current, maximum (None: 2 x typical)")
    v_en_on = Param(0.9, "V", "EN rising threshold (on), from the data sheet's EN high level")
    v_en_off = Param(None, "V", "EN falling threshold (off; None: the same as v_en_on)")
    en_pull = Param("none", "", "EN's internal pull: 'none', 'up' (to VIN) or 'down'")
    r_en_pull = Param(1e6, "ohm", "EN's internal pull resistance")
    i_limit = Param(None, "A", "output current limit (None: no limit)")
    corner = Param("typ", "", "typ, low or high (module notes)")

    def figures(self) -> dict:
        """The figures the corner picks: vout, v_drop, i_q."""
        c = _corner(self)
        drop_max = self.v_drop_max if self.v_drop_max is not None else 1.5 * self.v_drop
        iq_max = self.i_q_max if self.i_q_max is not None else 2.0 * self.i_q
        if c == "typ":
            return {"vout": self.vout, "v_drop": self.v_drop, "i_q": self.i_q}
        if c == "low":
            return {"vout": self.vout * (1 - self.vout_tol), "v_drop": drop_max, "i_q": iq_max}
        return {"vout": self.vout * (1 + self.vout_tol), "v_drop": self.v_drop, "i_q": iq_max}

    def build(self, b):
        fig = self.figures()
        en = self.EN.net if self.EN.connected else None
        if en is not None and self.en_pull != "none":
            if self.en_pull not in ("up", "down"):
                raise ValueError(f"{self.name}: en_pull {self.en_pull!r}; give none, up or down")
            b.resistor(self.EN, self.VIN if self.en_pull == "up" else self.GND, self.r_en_pull)
        v_off = self.v_en_off if self.v_en_off is not None else self.v_en_on
        self.reg = b.regulator(self.VIN, self.VOUT, self.GND, fig["vout"], fig["v_drop"],
                               self.r_out, fig["i_q"], en=self.EN if en is not None else None,
                               v_on=self.v_en_on, v_off=v_off, i_limit=self.i_limit)


# TVS and ESD ---------------------------------------------------------------------------------
IS_CLAMP = 1e-12  # A: saturation current of the fitted junctions (forward 0.53 V at 1 mA, N 1)
N_CLAMP = 1.0


def forward_drop(i: float) -> float:
    """Forward voltage of a fitted junction at current ``i`` (ideal diode, RS not included)."""
    return N_CLAMP * VT * math.log(i / IS_CLAMP + 1.0)


def clamp_card(v_br: float, i_t: float, v_c: float, i_pp: float, c_j: float,
               bidirectional: bool) -> dict:
    """SPICE diode card for one junction of a clamp that breaks down at ``v_br`` (at ``i_t``)
    and clamps at ``v_c`` (at ``i_pp``). Bidirectional: each of the two junctions breaks down
    at ``v_br`` less the other's forward drop, has half the series resistance and twice the
    capacitance (they are in series)."""
    if not 0 < v_br < v_c:
        raise ValueError(f"clamp: need 0 < v_br ({v_br:g} V) < v_c ({v_c:g} V)")
    if not 0 < i_t < i_pp:
        raise ValueError(f"clamp: need 0 < i_t ({i_t:g} A) < i_pp ({i_pp:g} A)")
    bv = v_br - (forward_drop(i_t) if bidirectional else 0.0)
    # at i_pp: junction voltage is bv plus n Vt ln(i_pp / i_t) above its breakdown (SPICE's
    # exponential breakdown), plus the forward drop of the other junction when bidirectional
    v_junction = bv + N_CLAMP * VT * math.log(i_pp / i_t)
    if bidirectional:
        v_junction += forward_drop(i_pp)
    rs = max(v_c - v_junction, 0.0) / i_pp
    if bidirectional:
        rs /= 2.0
    return {"IS": IS_CLAMP, "N": N_CLAMP, "BV": bv, "IBV": i_t, "RS": rs,
            "CJO": c_j * (2.0 if bidirectional else 1.0), "VJ": 0.7, "M": 0.33}


class _Clamp(Block):
    """Shared by TVS and ESD: breakdown figures and their corners."""

    confidence = "corners"
    category = "diode"

    v_rwm = Param(5.0, "V", "reverse stand-off (working) voltage")
    v_br = Param(None, "V", "breakdown voltage at i_t, typical (None: middle of min and max)")
    v_br_min = Param(6.4, "V", "breakdown voltage at i_t, minimum")
    v_br_max = Param(7.0, "V", "breakdown voltage at i_t, maximum")
    i_t = Param(10e-3, "A", "test current of the breakdown voltage")
    v_c = Param(9.2, "V", "clamping voltage at i_pp, maximum")
    i_pp = Param(10.0, "A", "peak pulse current of v_c (8/20 us or 10/1000 us, as the sheet says)")
    i_r = Param(1e-6, "A", "reverse leakage at v_rwm, maximum")
    bidirectional = Param(False, "", "two junctions in anti-series")
    corner = Param("typ", "", "typ, low or high (module notes)")

    def breakdown(self) -> float:
        c = _corner(self)
        if c == "low":
            return float(self.v_br_min)
        if c == "high":
            return float(self.v_br_max)
        return float(self.v_br) if self.v_br is not None else 0.5 * (self.v_br_min + self.v_br_max)

    def _clamp(self, b, a, k, c_j, tag="", bidirectional=None):
        """The clamp from ``a`` (anode side) to ``k``, with this corner's figures."""
        bi = bool(self.bidirectional if bidirectional is None else bidirectional)
        v_br = self.breakdown()
        # v_c is the sheet's maximum, met by a part at v_br_max: other corners clamp in
        # proportion to their breakdown (an assumption; sheets give v_c at the maximum only)
        v_c = self.v_c * v_br / float(self.v_br_max)
        card = clamp_card(v_br, self.i_t, v_c, self.i_pp, c_j, bi)
        if bi:
            mid = b.node(f"mid{tag}")
            b.junction_diode(mid, a, name=f"{self.name}.D{tag}1", **card)
            b.junction_diode(mid, k, name=f"{self.name}.D{tag}2", **card)
        else:
            b.junction_diode(a, k, name=f"{self.name}.D{tag}", **card)
        if _corner(self) == "low" and self.i_r > 0:
            b.resistor(a, k, self.v_rwm / self.i_r, name=f"{self.name}.RL{tag}")


class TVS(_Clamp):
    """Generic TVS diode (module notes). Pins as KiCad's ``Device:D_TVS``: 1 K (cathode, the
    protected line), 2 A (anode, ground); a bidirectional part's pins are interchangeable."""

    K = Analog(number="1")
    A = Analog(number="2")
    c_j = Param(100e-12, "F", "junction capacitance, typical (at 0 V or v_rwm, as the sheet says)")
    c_j_max = Param(None, "F", "junction capacitance, maximum (None: the typical)")

    def build(self, b):
        c_j = self.c_j_max if (_corner(self) == "high" and self.c_j_max is not None) else self.c_j
        self._clamp(b, self.A, self.K, c_j)


class ESD(_Clamp):
    """Generic ESD protection for one line (module notes). Pins: 1 IO, 2 GND, VCC (no
    number: connect it with ``pins`` in the part's ``[blocks]`` entry for a rail-to-rail part)."""

    IO = Analog(number="1")
    GND = Analog(number="2")
    VCC = Analog()
    c_io = Param(0.5e-12, "F", "IO capacitance to GND, typical")
    c_io_max = Param(None, "F", "IO capacitance to GND, maximum (None: the typical)")
    bidirectional = Param(True, "", "IO to GND clamp in both directions (no VCC)")
    v_br_min = Param(6.0, "V", "breakdown voltage at i_t, minimum")
    v_br_max = Param(9.0, "V", "breakdown voltage at i_t, maximum")
    i_t = Param(1e-3, "A", "test current of the breakdown voltage")
    v_c = Param(12.0, "V", "clamping voltage at i_pp, maximum")
    i_pp = Param(3.0, "A", "peak pulse current of v_c (8/20 us)")
    i_r = Param(100e-9, "A", "reverse leakage at v_rwm, maximum")

    def build(self, b):
        c_io = self.c_io_max if (_corner(self) == "high" and self.c_io_max is not None) else self.c_io
        if not self.VCC.connected:
            self._clamp(b, self.GND, self.IO, c_io)
            return
        # steering diodes, each with half the line's capacitance; the clamp across the rail
        steer = {"IS": IS_CLAMP, "N": N_CLAMP, "CJO": c_io / 2.0, "VJ": 0.7, "M": 0.33}
        b.junction_diode(self.IO, self.VCC, name=f"{self.name}.DU", **steer)
        b.junction_diode(self.GND, self.IO, name=f"{self.name}.DL", **steer)
        self._clamp(b, self.GND, self.VCC, c_io, tag="R", bidirectional=False)  # one way
