"""Hand-wound inductors described by how they are wound.

RF boards often list a coil as construction notes (turns, former, wire, core) rather than a part
number. These blocks turn those notes into an :class:`~quirket.blocks.Inductor`'s values:

- :class:`AirCoil`: a single-layer solenoid of round wire. Inductance is the current-sheet value
  (Nagaoka's coefficient, exact via elliptic integrals) with Rosa's correction for round wire
  and spacing. Self-capacitance is Medhurst's, in Knight's fit.
- :class:`ToroidCoil`: wire on a toroid core of stated ``al`` (nH per turn squared, from the
  core's datasheet): L = al N^2.

Both take the winding resistance from the wire's length with the skin effect of a round wire
(exact, Bessel functions) at ``f_ac``; it is one resistance at that frequency, so it is right
there and conservative below. The proximity effect of neighbouring turns, which can add as much
again on close-wound coils, and core loss (``rp``) are not computed: give ``rp`` from the core's
Q data, and treat the Q these blocks give as an upper bound.

References: H. Nagaoka, J. Coll. Sci. Tokyo 27 (1909); E. B. Rosa, Bull. Bur. Stand. 2 (1906),
Sci. Paper 31; R. G. Medhurst, Wireless Engineer 24 (1947); D. W. Knight, "Solenoid
inductance calculation" (g3ynh.info, 2016), for the closed forms of Rosa's H and Medhurst's
coefficient.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.special import ellipe, ellipk, jv

from quirket.blocks.passive import Inductor, _lossy_inductor
from quirket.core.block import Analog, Block, Param

MU0 = 4e-7 * math.pi
RHO_CU = 1.72e-8  # ohm m, annealed copper at 20 C (IACS)


def nagaoka(radius: float, length: float) -> float:
    """Nagaoka's coefficient of a current sheet of ``radius`` and ``length`` (exact)."""
    m = 4 * radius**2 / (4 * radius**2 + length**2)  # k^2
    k = math.sqrt(m)
    return 4 / (3 * math.pi * math.sqrt(1 - m)) * ((1 - m) / m * ellipk(m) - (1 - 2 * m) / m * ellipe(m) - k)


def rosa_h(n: float) -> float:
    """Rosa's mutual-inductance correction H for ``n`` turns (asymptotic series)."""
    return (math.log(2 * math.pi) - 1.5 - math.log(n) / (6 * n) - 0.33084236 / n
            - 1 / (120 * n**3) + 1 / (504 * n**5))


def solenoid_inductance(turns: float, diameter: float, pitch: float, wire_d: float) -> float:
    """Inductance (H) of a single-layer solenoid; ``diameter`` from wire centre to centre."""
    a, length = diameter / 2, turns * pitch
    sheet = MU0 * math.pi * a**2 * turns**2 / length * nagaoka(a, length)
    g = 1.25 - math.log(2 * pitch / wire_d)
    return sheet - MU0 * a * turns * (g + rosa_h(turns))


def medhurst_capacitance(diameter: float, length: float) -> float:
    """Self-capacitance (F) of a single-layer solenoid (Medhurst, Knight's fit)."""
    h = 0.1126 * length / diameter + 0.08 + 0.27 * math.sqrt(diameter / length)
    return h * diameter * 100 * 1e-12  # H pF per cm of diameter


def wire_resistance(length: float, wire_d: float, f: float, rho: float = RHO_CU) -> float:
    """Resistance (ohm) of a straight round wire at frequency ``f`` with the skin effect."""
    a = wire_d / 2
    r_dc = rho * length / (math.pi * a**2)
    if f <= 0:
        return r_dc
    delta = math.sqrt(rho / (math.pi * f * MU0))
    ka = (1 - 1j) / delta * a
    if abs(ka) > 600:  # deep skin: the ratio of J0 to J1 tends to -j
        return r_dc * (a / (2 * delta) + 0.25)
    z = (1 - 1j) / delta * rho / (2 * math.pi * a) * jv(0, ka) / jv(1, ka) * length
    return float(np.real(z))


class AirCoil(Inductor):
    """A single-layer air-cored coil wound on a former. Inductance, winding resistance at
    ``f_ac`` and self-capacitance come from the winding; ``l``, ``rs`` and ``cp``, when given,
    are not used."""

    turns = Param(10.0, "", "number of turns")
    former_d = Param(5e-3, "m", "former (inside) diameter")
    wire_d = Param(0.6e-3, "m", "wire diameter (bare copper)")
    pitch = Param(0.8e-3, "m", "turn-to-turn pitch (at least the wire diameter)")
    f_ac = Param(10e6, "Hz", "frequency the winding resistance is taken at")

    def values(self) -> dict:
        n, d, p = float(self.turns), float(self.former_d) + float(self.wire_d), float(self.pitch)
        if p < float(self.wire_d):
            raise ValueError(f"{self.name}: pitch {p:g} m is less than the wire diameter")
        return {"l": solenoid_inductance(n, d, p, float(self.wire_d)),
                "rs": wire_resistance(n * math.pi * d, float(self.wire_d), float(self.f_ac)),
                "cp": medhurst_capacitance(d, n * p)}

    def build(self, b):
        v = self.values()
        _lossy_inductor(self, b, v["l"], v["rs"], v["cp"], self.rp)


class ToroidCoil(Inductor):
    """Wire wound on a toroid core: L = al * turns^2, ``al`` from the core's datasheet. The
    winding resistance at ``f_ac`` comes from the turn length around the core's section.
    ``cp`` (self-capacitance) and ``rp`` (core loss) are taken as given."""

    al = Param(10e-9, "H", "inductance factor per turn squared (datasheet AL)")
    turns = Param(10.0, "", "number of turns")
    od = Param(17.5e-3, "m", "core outside diameter")
    id = Param(9.4e-3, "m", "core inside diameter")
    height = Param(4.8e-3, "m", "core height")
    wire_d = Param(0.6e-3, "m", "wire diameter (bare copper)")
    f_ac = Param(10e6, "Hz", "frequency the winding resistance is taken at")

    def values(self) -> dict:
        n, w = float(self.turns), (float(self.od) - float(self.id)) / 2
        turn = 2 * (w + float(self.height)) + math.pi * float(self.wire_d)  # wire centre round the section
        return {"l": float(self.al) * n**2,
                "rs": wire_resistance(n * turn, float(self.wire_d), float(self.f_ac)),
                "cp": float(self.cp)}

    def build(self, b):
        v = self.values()
        _lossy_inductor(self, b, v["l"], v["rs"], v["cp"], self.rp)


class Transformer(Block):
    """A wound transformer: primary P1 (dot) to P2, secondary S1 (dot) to S2, with an optional
    centre tap CT splitting the secondary into two equal halves. ``ratio`` is secondary to
    primary turns (impedance ratio ``ratio``^2); the primary's magnetising inductance is
    ``l_pri`` and every winding pair couples by ``k``. A generic part: its pins carry no
    numbers, so a project wires them by name (``pins = { P1 = "3", ... }`` in [blocks])."""

    category = "transformer"

    P1 = Analog()
    P2 = Analog()
    S1 = Analog()
    S2 = Analog()
    CT = Analog()

    ratio = Param(2.0, "", "secondary to primary turns (1:4 impedance is 2)")
    l_pri = Param(10e-6, "H", "primary (magnetising) inductance")
    k = Param(0.99, "", "coupling between windings")

    def build(self, b):
        lp, n, k = float(self.l_pri), float(self.ratio), float(self.k)
        if self.CT.connected:
            pairs = [(self.P1, self.P2), (self.S1, self.CT), (self.CT, self.S2)]
            ls = [lp, lp * (n / 2) ** 2, lp * (n / 2) ** 2]
        else:
            pairs = [(self.P1, self.P2), (self.S1, self.S2)]
            ls = [lp, lp * n**2]
        m = [[ls[i] if i == j else k * math.sqrt(ls[i] * ls[j]) for j in range(len(ls))]
             for i in range(len(ls))]
        b.coupled_inductors(pairs, m)
