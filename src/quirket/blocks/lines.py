"""Transmission line on analog nets: the transient, AC and S-parameter analyses all run it.

``TransmissionLine("TL1", p1="a", p2="b", length=0.1, z0=50, eps_eff=3.4, r_skin=1e-3)``.
Without loss it is the exact delay line (method of characteristics). With loss (``r``,
``r_skin``, ``g``, ``tan_d``, or a line model given as ``line``: any object with ``zc(f)``,
``gamma(f)`` and ``r_dc()``, such as :class:`quirket.rf.lines.Microstrip`) it is the exact
closed form in AC and S-parameters and, in a transient, the fitted passive network of
:mod:`quirket.core.lossyline` (bandwidth ``Circuit.run(line_fmax=...)``).

The RF line blocks (:mod:`quirket.rf.blocks`) are the same lines on RF pins (an envelope in a
transient); this one is for signal integrity: edges, reflections, loss and dispersion.
"""

from __future__ import annotations

import math

from quirket.core import elements as E
from quirket.core.block import Analog, Block, Param

C0 = 299_792_458.0


class TransmissionLine(Block):
    """Two-port line (module notes). Pins p1, n1 (port 1), p2, n2 (port 2); n1, n2 default
    to ground."""

    category = "line"
    p1 = Analog(number="1")
    n1 = Analog(number="2")
    p2 = Analog(number="3")
    n2 = Analog(number="4")

    length = Param(0.1, "m", "physical length")
    z0 = Param(50.0, "ohm", "characteristic impedance (high-frequency, lossless part)")
    eps_eff = Param(1.0, "", "effective permittivity: delay = length sqrt(eps_eff) / c")
    r = Param(0.0, "ohm/m", "DC series resistance")
    r_skin = Param(0.0, "ohm/m/sqrt(Hz)", "skin-effect resistance coefficient")
    g = Param(0.0, "S/m", "shunt conductance")
    tan_d = Param(0.0, "", "dielectric loss tangent")
    line = Param(None, "", "line model object (zc, gamma, r_dc); overrides the figures above")

    def model(self):
        from quirket.rf.lines import RLGC

        if self.line is not None:
            return self.line
        v = C0 / math.sqrt(float(self.eps_eff))
        return RLGC(float(self.r), float(self.z0) / v, float(self.g), 1.0 / (float(self.z0) * v),
                    float(self.r_skin), float(self.tan_d))

    def lossless(self) -> bool:
        return self.line is None and not (self.r or self.r_skin or self.g or self.tan_d)

    def build(self, b):
        n1 = self.n1 if self.n1.connected else "GND"
        n2 = self.n2 if self.n2.connected else "GND"
        if self.lossless():
            td = float(self.length) * math.sqrt(float(self.eps_eff)) / C0
            b.tline(self.p1, n1, self.p2, n2, float(self.z0), td, name=self.name)
            return
        b._add(E.ACLine(self.name, b._n(self.p1), b._n(n1), b._n(self.p2), b._n(n2),
                        self.model(), float(self.length)))
