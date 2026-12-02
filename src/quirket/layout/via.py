"""Signal vias as circuit elements (M5 stage D): barrel R and L, pad capacitance.

Closed forms (Johnson and Graham, *High-Speed Digital Design*, Prentice Hall 1993, section 7.3,
converted from inches to mm):

* barrel inductance  L = 0.2 nH/mm * h * (ln(4 h / d) + 1),  h barrel length, d drill;
* pad capacitance    C = 1.41 pF/in * er * T * D1 / (D2 - D1),  T board thickness the via
  crosses, D1 pad diameter, D2 antipad (clearance hole) diameter in the planes;
* barrel resistance  R = rho h / (pi (d - t) t),  plating thickness t (default 25 um).

The antipad is measured on the board: on each copper layer the via crosses that has fill of
another net around it, the distance from the via centre to the nearest fill edge (8 rays). A
via with no plane around it gets no pad capacitance.

Gate G4c compares these with openEMS (vault/Milestones/M5-layout/Decisions/Layout - stage D
plan.md).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from quirket.layout.stackup import RHO_CU, _ray_to_fill

PLATING = 0.025  # mm, barrel copper (IPC-6012 class 2 averages 20 um at least)


def via_inductance(h: float, d: float) -> float:
    """H, for a barrel h mm long with drill d mm."""
    return 0.2e-9 * h * (math.log(4 * h / d) + 1)


def via_capacitance(t: float, er: float, d_pad: float, d_antipad: float) -> float:
    """F, pad to planes for a via crossing t mm of board."""
    if d_antipad <= d_pad:
        return 0.0
    return 1.41e-12 * er * (t / 25.4) * d_pad / (d_antipad - d_pad)


def via_resistance(h: float, d: float, plating: float = PLATING) -> float:
    """Ohm, plated barrel h mm long with drill d mm."""
    return RHO_CU * h * 1e-3 / (math.pi * (d - plating) * plating * 1e-6)


@dataclass
class ViaInfo:
    x: float
    y: float
    drill: float
    size: float
    antipad: float | None  # mm diameter, None if no plane around it
    er: float


class ViaModel:
    """Per-via numbers for one net (index as in `build_graph`: the net's vias in file order)."""

    def __init__(self, pcb, st, net: str):
        self.pcb, self.st, self.net = pcb, st, net
        self.vias = [v for v in pcb.vias if v.net == net]
        self.copper = [x for x in st.layers if x.kind == "copper"]
        self._info: dict[int, ViaInfo] = {}

    def info(self, i: int) -> ViaInfo:
        if i not in self._info:
            v = self.vias[i]
            ds = []
            for cu in self.copper:
                rays = [_ray_to_fill(self.pcb, cu.name, self.net, v.x, v.y,
                                     math.cos(a), math.sin(a), v.size / 2)
                        for a in (k * math.pi / 4 for k in range(8))]
                rays = [r for r in rays if r is not None and r < 2.0]
                if len(rays) >= 6:  # surrounded by fill: a plane with a clearance hole
                    ds.append(2 * min(rays))
            diel = [x for x in self.st.layers if x.kind == "dielectric"]
            er = (sum(x.er * x.t for x in diel) / sum(x.t for x in diel)) if diel else 4.5
            self._info[i] = ViaInfo(v.x, v.y, v.drill, v.size,
                                    sum(ds) / len(ds) if ds else None, er)
        return self._info[i]

    def barrel(self, i: int, layer_a: str, layer_b: str) -> tuple[float, float, float]:
        """(length mm, R ohm, L H) of the barrel between two copper layers."""
        a, b = self.st.copper(layer_a), self.st.copper(layer_b)
        h = abs((a.z_top + a.z_bot) / 2 - (b.z_top + b.z_bot) / 2)
        d = self.vias[i].drill
        return h, via_resistance(h, d), via_inductance(h, d)

    def pad_capacitance(self, i: int, layers: list[str]) -> float:
        """F, for the part of the board between the outermost layers it connects."""
        inf = self.info(i)
        if inf.antipad is None:
            return 0.0
        zs = [self.st.copper(x) for x in layers]
        t = max(x.z_bot for x in zs) - min(x.z_top for x in zs)
        return via_capacitance(t, inf.er, inf.size, inf.antipad)
