"""Same netlist in Quirket and ngspice; tolerances from the M1 gate (1 % p-p, 50 ps)."""

import pytest

from quirket import Circuit
from quirket.blocks import Capacitor, Diode, Inductor, Resistor, VPulse
from quirket.boards.rs422 import make_channel
from quirket.bridges import TwistedPair
from quirket.compare import edge_errors, tube_error
from quirket.io import ngspice

pytestmark = pytest.mark.reference
NG = "reltol=1e-5 abstol=1e-12 vntol=1e-8 rshunt=1e12"


def _check(c, r, stop, nets, level, maxstep=1e-9, vtol=0.01, ttol=50e-12):
    ref = ngspice.run(c.spice(stop=stop, options=NG, maxstep=maxstep))
    for n in nets:
        q, g = r.v(n), ref[n.lower()]
        assert tube_error(q, g, ttol) <= vtol * (g.max - g.min), n
    q, g = r.v(nets[0]), ref[nets[0].lower()]
    e, nr, nt = edge_errors(q, g, level, min_sep=10e-9)
    assert nr == nt and e <= ttol


def test_rlc_diode():
    c = Circuit("rlcd")
    c.add(VPulse("V1", "in", "GND", v1=0, v2=1, td=0.2e-6, tr=5e-9, tf=5e-9, pw=1e-6, per=2e-6))
    c.add(Resistor("R1", "in", "a", 30))
    c.add(Inductor("L1", "a", "out", 1e-6))
    c.add(Capacitor("C1", "out", "GND", 100e-12))
    c.add(Diode("D1", "out", "k", i_s=1e-14))
    c.add(Resistor("R2", "k", "GND", 100))
    r = c.run(2e-6, reltol=1e-5)
    _check(c, r, 2e-6, ["out", "k"], 0.5)


@pytest.mark.parametrize("model", ["lossless", "lossy"])
def test_cable(model):
    c = Circuit("tl")
    c.add(VPulse("V1", "s", "GND", v1=0, v2=3, td=100e-9, tr=5e-9, tf=5e-9, pw=1e-6, per=2e-6))
    c.add(Resistor("RS", "s", "a1", 60))
    c.add(Resistor("RG", "b1", "GND", 60))
    c.add(TwistedPair("W1", a1="a1", b1="b1", a2="a2", b2="b2", length=20, model=model))
    c.add(Resistor("RL", "a2", "b2", 1e3))
    c.add(Resistor("RB", "b2", "GND", 1e3))
    r = c.run(1.5e-6, reltol=1e-4)
    _check(c, r, 1.5e-6, ["a2", "a1"], 1.0)


def test_rs422_channel_short():
    c = make_channel(10.0, 1_000_000, data=b"\x35")
    r = c.run(14e-6, reltol=1e-4)
    _check(c, r, 14e-6, ["RXA", "RXB", "TXA", "TXB"], 2.5)
