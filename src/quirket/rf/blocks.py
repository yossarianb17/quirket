"""RF blocks for circuits: S-parameter N-ports and frequency-domain lines.

Pin API sketch section 7: an RF port is an analog pin with a reference impedance, so these blocks
sit on the same nets as everything else. Stage A (this milestone stage) runs them in AC and
S-parameter analysis only; transient use (vector fitting, convolution) is M6 stage B.
"""

from __future__ import annotations

from pathlib import Path

from quirket.core import elements as E
from quirket.core.block import Analog, Block, Param
from quirket.rf import touchstone
from quirket.rf.lines import RLGC, Microstrip
from quirket.rf.network import Network


class SParams(Block):
    """N-port from a Touchstone file or a :class:`Network`.

    ``SParams("LNA1", "amp.s2p", port1="RF_IN", port2="RF_OUT")``. Ports are referenced to
    ``ref`` (GND by default); pass ``ref1=...`` etc. for a port with its own return net.
    """

    def __init__(self, name, data, ref="GND", **ports):
        net = data if isinstance(data, Network) else touchstone.read(Path(data))
        self.network = net
        n = net.n_ports
        if type(self) is SParams:
            attrs = {}
            for k in range(1, n + 1):
                attrs[f"port{k}"] = Analog(number=str(2 * k - 1))
                attrs[f"ref{k}"] = Analog(number=str(2 * k))
            self.__class__ = type(f"SParams{n}", (SParams,), attrs)
        kw = {f"ref{k}": ref for k in range(1, n + 1)}
        kw.update(ports)
        super().__init__(name, **kw)
        missing = [f"port{k}" for k in range(1, n + 1) if f"port{k}" not in self._nets]
        if missing:
            raise TypeError(f"{name}: {', '.join(missing)} not wired")

    def build(self, b):
        nets = []
        for k in range(1, self.network.n_ports + 1):
            nets += [self._nets[f"port{k}"], self._nets[f"ref{k}"]]
        b._add(E.SParamElement(self.name, nets, self.network))


class _Line(Block):
    p1 = Analog(number="1")
    n1 = Analog(number="2")
    p2 = Analog(number="3")
    n2 = Analog(number="4")
    length = Param(0.01, "m", "physical length")

    def model(self):
        raise NotImplementedError

    def build(self, b):
        b._add(E.ACLine(self.name, self.p1.net, self.n1.net, self.p2.net, self.n2.net,
                        self.model(), self.length))


class LossyLine(_Line):
    """RLGC line (per-metre constants, optional skin effect and loss tangent). AC only."""

    r = Param(0.0, "ohm/m", "series resistance")
    l = Param(250e-9, "H/m", "series inductance")
    g = Param(0.0, "S/m", "shunt conductance")
    c = Param(100e-12, "F/m", "shunt capacitance")
    r_skin = Param(0.0, "ohm/m/sqrt(Hz)", "skin-effect resistance coefficient")
    tan_d = Param(0.0, "", "dielectric loss tangent")

    def model(self):
        return RLGC(self.r, self.l, self.g, self.c, self.r_skin, self.tan_d)


class MicrostripLine(_Line):
    """Microstrip (Hammerstad-Jensen, Kirschning-Jansen dispersion, conductor and dielectric
    loss). AC only. ``n1``/``n2`` are the ground plane under each end."""

    w = Param(1e-3, "m", "strip width")
    h = Param(0.5e-3, "m", "substrate height")
    er = Param(4.3, "", "substrate relative permittivity")
    t = Param(35e-6, "m", "copper thickness")
    tan_d = Param(0.0, "", "substrate loss tangent")
    rho = Param(1.72e-8, "ohm m", "conductor resistivity")
    rough = Param(0.0, "m", "RMS conductor roughness")

    def model(self):
        return Microstrip(self.w, self.h, self.er, self.t, self.tan_d, self.rho, self.rough)
