"""Stage B3: rational fits and the dynamic envelope."""

import numpy as np
import pytest

from quirket import Circuit
from quirket.blocks import Capacitor, Inductor
from quirket.rf.blocks import RFLoad, RFSource, SParams
from quirket.rf.vectfit import fit_auto, vector_fit


def test_vector_fit_recovers_poles_and_fits_a_delay():
    om = 2 * np.pi * np.linspace(-1e9, 1e9, 401)
    s = 1j * om
    p = np.array([-1e8 + 2e9j, -2e8 - 1e9j, -5e7 + 0.3e9j])
    r = np.array([1e8, 2e8j, -3e7])
    f = 0.1 + (r / (s[:, None] - p)).sum(1)
    fit = vector_fit(s, f, 3)
    assert fit.rms_rel < 1e-10
    assert np.allclose(np.sort_complex(fit.poles), np.sort_complex(p), rtol=1e-6)
    delay = fit_auto(s, np.exp(-1j * om * 1e-9), tol=1e-6)
    assert delay.rms_rel < 1e-6 and np.all(delay.poles.real < 0)
    const = fit_auto(s, np.full(s.size, 2.0 + 1j))
    assert const.poles.size == 0 and const.d[0] == pytest.approx(2 + 1j)


def _rc(p_dbm, c=1e-12, fc=1e9):
    circ = Circuit("rc")
    circ.add(RFSource("SRC", out="N", f=fc, p_dbm=p_dbm))
    circ.add(Capacitor("C1", "N", "GND", c))
    circ.add(RFLoad("LOAD", inp="N"))
    return circ


def test_single_pole_step_matches_the_closed_form():
    c, fc, t0 = 1e-12, 1e9, 100e-12
    circ = _rc([(0.0, None), (t0, None), (t0 + 1e-15, 0.0)], c, fc)
    res = circ.run(400e-12, rf_points=41)
    d = res.rf.dynamic(0.05e-12)
    amp = res.rf.sources[0].amp(1.0)
    lam = 1 / (25.0 * c) + 1j * 2 * np.pi * fc  # C dx/dt + (1/25 + j w C) x = amp / 50
    x_ss = (amp / 50.0) / (c * lam)
    t = d.t
    ref = np.where(t > t0, x_ss * (1 - np.exp(-lam * (t - t0))), 0.0)
    got = d.phasor("N")
    # an input step between samples costs a first-order error (about 2 dt / tau here)
    assert np.max(np.abs(got - ref)) / abs(x_ss) < 1e-2
    late = t > t0 + 20e-12
    assert np.max(np.abs(got[late] - ref[late])) / abs(x_ss) < 1e-3
    assert np.abs(got[-1] - res.rf.phasor("N")[-1]) / abs(x_ss) < 2e-5  # settles to B1 (12 time constants)


def test_sparameter_block_follows_the_lumped_filter():
    fc = 500e6
    parts = [("L1", "IN", "M1", 47e-9), ("C1", "M1", "M2", 2.2e-12),
             ("L2", "M2", "GND", 6.8e-9), ("C2", "M2", "GND", 15e-12),
             ("L3", "M2", "M3", 47e-9), ("C3", "M3", "OUT", 2.2e-12)]

    def add_filter(circ):
        for name, a, b, v in parts:
            circ.add((Inductor if name[0] == "L" else Capacitor)(name, a, b, v))

    pts = [(0.0, None)] + [(5e-9 + 6e-9 * k / 24, 20 * np.log10(max(
        (1 - np.cos(np.pi * k / 24)) / 2, 1e-12))) for k in range(1, 25)]
    lumped = Circuit("l")
    lumped.add(RFSource("SRC", out="IN", f=fc, p_dbm=pts))
    add_filter(lumped)
    lumped.add(RFLoad("LOAD", inp="OUT"))
    fl = Circuit("f")
    add_filter(fl)
    net = fl.sparams(np.linspace(10e6, 1.5e9, 601), ["IN", "OUT"])
    sblock = Circuit("s")
    sblock.add(RFSource("SRC", out="IN", f=fc, p_dbm=pts))
    sblock.add(SParams("F", net, port1="IN", port2="OUT"))
    sblock.add(RFLoad("LOAD", inp="OUT"))
    a = lumped.run(40e-9, rf_points=41).rf.dynamic(20e-12)
    b = sblock.run(40e-9, rf_points=41).rf.dynamic(20e-12)
    rep = {x["element"]: x for x in b.fit_report()}
    assert rep["F"]["poles"] > 0 and rep["F"]["fit_error"] < 1e-4
    va, vb = a.phasor("OUT"), b.phasor("OUT")
    assert np.max(np.abs(va - vb)) / np.max(np.abs(va)) < 1e-3
    # the quasi-static envelope is far off during the edge
    qs = lumped.run(40e-9, rf_points=401).rf
    vq = np.interp(a.t, qs.t, np.abs(qs.phasor("OUT")))
    assert np.max(np.abs(vq - np.abs(va))) / np.max(np.abs(va)) > 0.1


def test_switch_blend_from_settled_states_matches_quasi_static():
    # a memoryless switch: mid-blend states are rebuilt from the settled throws (rf_anchors),
    # and a network with no memory must give the quasi-static envelope at every step
    from quirket import Block, Digital
    from quirket.rf.blocks import SPnT

    class Toggle(Block):
        a = Digital(out=True)

        async def process(self):
            self.a.set(0)
            await self.delay(1e-6)
            self.a.set(1)

    c = Circuit("spdt")
    c.add(Toggle("CTL", a="SEL"))
    c.add(RFSource("SRC", out="IN", f=2e9, p_dbm=0.0))
    c.add(SPnT("SW", throws=2, controls=1, table={(0,): 1, (1,): 2}, rfc="IN", rf1="O1",
               rf2="O2", c1="SEL", t_switch=100e-9))
    c.add(RFLoad("L1", inp="O1"))
    c.add(RFLoad("L2", inp="O2"))
    r = c.run(2e-6, rf_points=201)
    d = r.rf.dynamic(5e-9)
    states = {k[0] for k in d.keys}
    assert any(0.0 < k[2] < 1.0 for k in states)  # the run passes through blend states
    for node in ("O1", "O2"):
        dyn = d.v(node).y
        # each step uses the states at its midpoint
        qs = np.array([r.rf.v(node).at(float(t) - (2.5e-9 if t > 0 else 0.0)) for t in d.t])
        assert np.max(np.abs(dyn - qs)) < 1e-9 * np.max(np.abs(qs)) + 1e-12
