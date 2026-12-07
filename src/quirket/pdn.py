"""Power-delivery network (PDN) checks: the impedance a load sees looking into a supply rail
over frequency, against a target impedance, and where it resonates.

``impedance(circuit, rail, freqs)`` injects a 1 A small-signal current at ``rail`` (to
``ref``) at the DC operating point (regulators linearised there, sources shorted, every
decoupling capacitor with its ESR and ESL as the parts give them) and returns
:class:`PDNReport`. ``target_impedance(v_rail, ripple, i_step)`` is the usual flat target
``v_rail x ripple / i_step``. A report lists the bands above target and the anti-resonance
peaks (local maxima of |Z|), the usual places a decap bank fails.

Planes: with ``[layout] power = [...]`` and ``plane_ac = true`` a power net's plane is a cavity
over its reference plane in AC (:mod:`quirket.layout.cavity`), so the impedance at a rail
includes the plane's capacitance, its spreading inductance between pins and its resonances;
``plane_resonances(circuit, net)`` lists the plane's own modes. The power nets' tracks and vias
carry their inductance there too (``[layout] power_inductance``, default on), so the distance
from a decoupling capacitor to a pin shows. Not modelled here: the regulator's control-loop bandwidth
beyond what its block models, and the load's own current spectrum (run a transient with a
current step for that).
Decision: vault/Milestones/M8-mixed-signal/Decisions/PDN - impedance.md.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def target_impedance(v_rail: float, ripple: float, i_step: float) -> float:
    """Flat target impedance (ohm): allowed ripple (fraction of ``v_rail``) over the load step."""
    if i_step <= 0:
        raise ValueError("i_step must be > 0")
    return float(v_rail) * float(ripple) / float(i_step)


@dataclass
class PDNReport:
    f: np.ndarray
    z: np.ndarray  # complex ohm
    target: float | None = None

    @property
    def mag(self) -> np.ndarray:
        return np.abs(self.z)

    def bands_over(self, target: float | None = None) -> list[tuple[float, float, float]]:
        """(f_low, f_high, worst |Z|) of every contiguous band above ``target``."""
        target = self.target if target is None else target
        if target is None:
            raise ValueError("give a target impedance")
        over = self.mag > target
        out, k = [], 0
        while k < over.size:
            if over[k]:
                j = k
                while j + 1 < over.size and over[j + 1]:
                    j += 1
                out.append((float(self.f[k]), float(self.f[j]), float(self.mag[k:j + 1].max())))
                k = j + 1
            else:
                k += 1
        return out

    @property
    def passed(self) -> bool:
        return self.target is None or not self.bands_over()

    def summary(self) -> dict:
        worst = int(np.argmax(self.mag))
        out = {"max_ohm": float(self.mag[worst]), "f_max_hz": float(self.f[worst])}
        if self.target is not None:
            out["target_ohm"] = float(self.target)
            out["bands_over"] = len(self.bands_over())
        return out

    def curves(self) -> dict:
        series = {"|Z|": (self.f, self.mag)}
        if self.target is not None:
            series["target"] = (self.f, np.full(self.f.size, float(self.target)))
        return {"Impedance": {"series": series, "x": "frequency (Hz)", "y": "ohm",
                              "logx": True, "logy": True}}

    def peaks(self, min_ratio: float = 1.05) -> list[tuple[float, float]]:
        """(f, |Z|) of the anti-resonances: local maxima at least ``min_ratio`` above both
        neighbouring minima."""
        m = self.mag
        out = []
        for k in range(1, m.size - 1):
            if m[k] >= m[k - 1] and m[k] > m[k + 1]:
                lo_l = m[:k].min()
                lo_r = m[k + 1:].min()
                if m[k] >= min_ratio * max(lo_l, lo_r):
                    out.append((float(self.f[k]), float(m[k])))
        return out


def plane_resonances(circuit, net: str, count: int = 6) -> list[float]:
    """The lowest ``count`` cavity modes (Hz) of ``net``'s plane in a circuit built with
    ``[layout] plane_ac = true`` (ports open, no loss)."""
    from quirket.layout.cavity import PlaneNetwork

    for blk in circuit.blocks.values():
        if isinstance(blk, PlaneNetwork) and blk.cavity.net == net:
            return [float(x) for x in blk.cavity.resonances(count)]
    raise ValueError(f"no plane model of {net!r} in this circuit (set [layout] power to "
                     "include it and plane_ac = true)")


def impedance(circuit, rail: str, freqs, ref: str = "GND", target: float | None = None,
              gmin: float = 1e-12) -> PDNReport:
    """Impedance looking into ``rail`` (to ``ref``) at ``freqs`` (Hz)."""
    f = np.atleast_1d(np.asarray(freqs, dtype=float))
    key = rail if ref in ("GND", "0", "gnd") else (rail, ref)
    ac = circuit.ac(f, {key: 1.0}, gmin=gmin)
    return PDNReport(f, ac.v(rail, ref if ref not in ("GND", "0", "gnd") else None), target)
