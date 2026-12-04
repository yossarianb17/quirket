"""IBIS buffer import (quirket.io.ibis, quirket.parts.io_buffer): the reader, the DC load line
of the I-V tables against a direct root solve, the calibrated edge against the file's [Ramp]
figure in the [Ramp] fixture, the same buffer against ngspice running its B-source form, the
receiver thresholds, the enable and an open-drain output.
Decision: vault/Milestones/M8-mixed-signal/Decisions/SI - IBIS buffers.md."""

from pathlib import Path

import numpy as np
import pytest

from quirket.blocks import Capacitor, Resistor, VSource
from quirket.core.block import Block, Digital
from quirket.core.circuit import Circuit
from quirket.io import ibis, ngspice
from quirket.parts.io_buffer import IBISBuffer, load_line, model_tables

DEMO = str(Path(__file__).parent / "fixtures" / "ibis" / "demo.ibs")
needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")


class Pattern(Block):
    """Drives Q through (time, level) steps."""

    Q = Digital(out=True)

    def __init__(self, name, steps=(), **kw):
        super().__init__(name, **kw)
        self.steps = list(steps)

    async def process(self):
        t_prev = 0.0
        for t, lv in self.steps:
            await self.delay(t - t_prev)
            self.Q.set(lv)
            t_prev = t


def test_reader():
    f = ibis.load(DEMO)
    assert f.component == "QDEMO1"
    assert f.package["l_pkg"].at("max") == pytest.approx(3.5e-9)
    assert f.pin_parasitics("1") == pytest.approx((0.4, 4.1e-9, 1.1e-12))
    assert f.pin_parasitics("2", "min") == pytest.approx((0.2, 2.5e-9, 0.6e-12))
    dq, inp, od = f.model("dq"), f.model("IN"), f.model("OD")
    assert (dq.kind, inp.kind, od.kind) == ("io", "input", "open_drain")
    assert dq.rails("min") == (3.0, 0.0)
    assert dq.c_comp.at("max") == pytest.approx(3e-12)
    assert inp.c_comp.at("max") == pytest.approx(3e-12)  # NA falls back to typ
    assert dq.ramp.dt_r.at("typ") == pytest.approx(0.55e-9)
    assert dq.ramp.dv_f.at("max") == pytest.approx(1.95)
    assert od.ramp.dt_r.at() is None
    assert dq.ignored == ["rising_waveform"]
    assert ibis.number("1.5M") == 1.5e6 and ibis.number("1.5m") == 1.5e-3
    assert ibis.number("2.5pF") == pytest.approx(2.5e-12) and ibis.number("NA") is None
    # a comment character other than '|'
    g = ibis.parse("[Comment Char] #_char\n# a note\n[Component] X # trailing\n"
                   "[Model] M\nModel_type Output\n[Pulldown]\n0 0 NA NA\n1 0.01 NA NA\n[End]\n")
    assert g.component == "X" and g.model("M").tables["pulldown"].at("max")[1] == [0, 0.01]


def _static(level, corner, r, to_vcc):
    c = Circuit("ibis_dc")
    c.add(IBISBuffer("U1", PAD="pad", file=DEMO, model="DQ", corner=corner, package=False,
                     init=level))
    c.add(VSource("VCC", p="vcc", n="GND", dc=ibis.load(DEMO).model("DQ").rails(corner)[0]))
    c.add(Resistor("RL", a="pad", b="vcc" if to_vcc else "GND", value=r))
    return c


@pytest.mark.parametrize(("level", "corner", "r", "to_vcc"),
                         [(1, "typ", 50.0, False), (0, "typ", 50.0, True),
                          (1, "min", 100.0, False), (0, "max", 100.0, True)])
def test_dc_load_line_matches_root_solve(level, corner, r, to_vcc):
    """The pad voltage into a resistor is the table load line (tables, interpolation, the
    clamps and the corner's rails): 10 uV."""
    m = ibis.load(DEMO).model("DQ")
    v_hi, v_lo = m.rails(corner)
    ref = load_line(model_tables(m, corner), v_hi, v_lo, r, v_hi if to_vcc else 0.0,
                    float(level), 1.0 - level)
    res = _static(level, corner, r, to_vcc).run(5e-9)
    assert res.v("pad").y[-1] == pytest.approx(ref, abs=1e-5)
    assert (ref > 1.5) == bool(level)


def _edge(rising, corner):
    m = ibis.load(DEMO).model("DQ")
    v_hi, _ = m.rails(corner)
    c = Circuit("ibis_ramp")
    c.add(Pattern("P", Q="a", steps=[(1e-9, 1 - rising), (5e-9, rising)]))
    c.add(IBISBuffer("U1", A="a", PAD="pad", file=DEMO, model="DQ", corner=corner,
                     package=False, init=1 - rising))
    c.add(VSource("VCC", p="vcc", n="GND", dc=v_hi))
    c.add(Resistor("RL", a="pad", b="GND" if rising else "vcc", value=m.ramp.r_load))
    res = c.run(15e-9, reltol=1e-5, max_step=10e-12)
    w = res.v("pad")
    v0, v1 = np.interp(4.9e-9, w.t, w.y), w.y[-1]
    t20 = w.crossings(v0 + 0.2 * (v1 - v0))[0]
    t80 = w.crossings(v0 + 0.8 * (v1 - v0))[0]
    return t80 - t20, m.ramp


@pytest.mark.parametrize("corner", ["typ", "max"])
@pytest.mark.parametrize("rising", [True, False])
def test_edge_in_ramp_fixture_matches_file(rising, corner):
    """The calibrated switching ramp gives the [Ramp] dt (20-80 %) into the R_load fixture: 0.5 %."""
    t2080, ramp = _edge(rising, corner)
    dt = (ramp.dt_r if rising else ramp.dt_f).at(corner)
    assert t2080 == pytest.approx(dt, rel=0.005)


def _line_bench():
    c = Circuit("ibis_ng")
    c.add(Pattern("P", Q="a", steps=[(1e-9, 0), (3e-9, 1), (13e-9, 0)]))
    c.add(IBISBuffer("U1", A="a", PAD="pad", VCC="vcc", file=DEMO, model="DQ", pin="1"))
    c.add(VSource("VCC", p="vcc", n="GND", dc=3.3))
    c.add(Resistor("RS", a="pad", b="far", value=22.0))
    c.add(Capacitor("CL", a="far", b="GND", value=5e-12))
    return c


@needs_ngspice
def test_buffer_with_package_matches_ngspice():
    """The whole buffer (package R-L-C, C_comp, tables with clamps, both edges) against
    ngspice running the netlist's B-source form of the same tables: 5 mV."""
    c = _line_bench()
    res = c.run(25e-9, reltol=1e-5, max_step=20e-12)
    ref = ngspice.run(c.spice(stop=25e-9, options="reltol=1e-5", maxstep=10e-12,
                              save=["pad", "far"]))
    t = np.linspace(0.5e-9, 25e-9, 2000)
    for n in ("pad", "far"):
        ours = np.interp(t, res.v(n).t, res.v(n).y)
        theirs = np.interp(t, ref[n].t, ref[n].y)
        assert np.max(np.abs(ours - theirs)) < 5e-3, n
    assert res.v("far").y.max() > 3.0  # it switched high


def test_receiver_thresholds_and_hysteresis():
    c = Circuit("ibis_rx")
    c.add(VSource("VS", p="src", n="GND", pwl=[(0, 0), (10e-9, 3.3), (20e-9, 0)]))
    c.add(Resistor("RS", a="src", b="pin", value=10.0))
    c.add(IBISBuffer("U1", PAD="pin", Y="y", file=DEMO, model="IN", package=False))
    res = c.run(20e-9, reltol=1e-5, max_step=20e-12)
    ev = res.d("y").events
    rise = next(t for t, lv in ev if lv == 1)
    fall = next(t for t, lv in ev if lv == 0 and t > rise)
    # the input follows the source closely (10 ohm, 3 pF): 2.0 V up at ~6.06 ns, 0.8 V at ~17.6
    assert rise == pytest.approx(2.0 / 3.3 * 10e-9, abs=0.1e-9)
    assert fall == pytest.approx(10e-9 + (1 - 0.8 / 3.3) * 10e-9, abs=0.1e-9)


def test_enable_and_open_drain():
    c = Circuit("ibis_en")
    c.add(VSource("VCC", p="vcc", n="GND", dc=3.3))
    c.add(Pattern("P", Q="en", steps=[(1e-9, 0), (20e-9, 1)]))
    c.add(IBISBuffer("U1", PAD="pad", EN="en", file=DEMO, model="DQ", package=False, init=0))
    c.add(Resistor("RP", a="pad", b="vcc", value=10e3))
    c.add(Pattern("Q", Q="od", steps=[(1e-9, 1), (20e-9, 0)]))
    c.add(IBISBuffer("U2", PAD="int", A="od", file=DEMO, model="OD", package=False, init=1))
    c.add(Resistor("RI", a="int", b="vcc", value=1e3))
    res = c.run(40e-9, reltol=1e-5, max_step=50e-12)
    pad, od = res.v("pad"), res.v("int")
    assert np.interp(15e-9, pad.t, pad.y) > 3.2  # off: the pull-up holds it high
    assert pad.y[-1] < 0.2  # enabled, driving low
    assert np.interp(15e-9, od.t, od.y) > 3.2  # open drain released
    assert od.y[-1] < 0.3  # pulling low
