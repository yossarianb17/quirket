"""Supply draw of an RF amplifier (issue #60): ``idd`` at the data sheet's operating VDD
(``v_idd``), apart from the gain thresholds; its slope (``didd_dv``) and temperature coefficient
(``tc_idd``); the tabulated load (IVLoad) against ngspice running its B-source form.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Parts - supply behaviour.md."""

import numpy as np
import pytest

from quirket import Circuit
from quirket.blocks import Resistor, VSource
from quirket.core.block import Analog, Block
from quirket.io import ngspice
from quirket.rf import Network, RFAmp

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")


def _net():
    f = np.linspace(1e9, 2e9, 3)
    s = np.zeros((3, 2, 2), complex)
    s[:, 1, 0] = 10.0
    return Network(f, s)


def _draw(vdd, **kw):
    c = Circuit("bias")
    c.add(VSource("V5", "VDD", "GND", dc=vdd))
    c.add(RFAmp("U1", _net(), inp="IN", out="OUT", vdd="VDD", v_on=4.5, v_off=2.0, **kw))
    return -c.run(1e-6).i("V5").y[-1]


def test_idd_at_v_on_by_default():
    """Unchanged when v_idd is not given: idd at v_on, a resistor."""
    assert _draw(5.0, idd=0.06) == pytest.approx(5.0 / (4.5 / 0.06), rel=1e-6)


def test_idd_at_its_own_voltage_apart_from_the_gain_threshold():
    """The issue's case: 60 mA at 5.0 V while full gain starts at 4.5 V."""
    assert _draw(5.0, idd=0.06, v_idd=5.0) == pytest.approx(0.060, rel=1e-6)
    assert _draw(4.0, idd=0.06, v_idd=5.0) == pytest.approx(0.048, rel=1e-6)


def test_slope_and_knee():
    """idd + didd_dv (V - v_idd) down to v_off, then linearly to 0 A at 0 V."""
    kw = {"idd": 0.06, "v_idd": 5.0, "didd_dv": 0.016}
    assert _draw(5.0, **kw) == pytest.approx(0.060, rel=1e-6)
    assert _draw(5.5, **kw) == pytest.approx(0.068, rel=1e-6)
    assert _draw(3.0, **kw) == pytest.approx(0.028, rel=1e-6)
    assert _draw(1.0, **kw) == pytest.approx(0.012 / 2, rel=1e-6)  # half the knee's 12 mA
    assert _draw(0.0, **kw) == pytest.approx(0.0, abs=1e-9)


def test_knee_where_the_slope_reaches_zero():
    """A steep slope reaches 0 A above v_off: the knee moves up to there."""
    a = RFAmp("U1", _net(), inp="IN", out="OUT", vdd="VDD", idd=0.06, v_idd=5.0,
              didd_dv=0.04, v_off=2.0)
    v, i = a.supply_curve()
    assert v == pytest.approx([0.0, 3.5, 5.0])
    assert i == pytest.approx([0.0, 0.0, 0.06])


def test_temperature_coefficient():
    kw = {"idd": 0.06, "v_idd": 5.0, "didd_dv": 0.016, "tc_idd": 50e-6}
    assert _draw(5.0, temp=85.0, **kw) == pytest.approx(0.063, rel=1e-6)
    assert _draw(5.0, temp=-40.0, **kw) == pytest.approx(0.06 - 65 * 50e-6, rel=1e-6)


def test_bad_figures_are_errors():
    with pytest.raises(ValueError, match="must be > 0"):
        RFAmp("U1", _net(), inp="IN", out="OUT", vdd="VDD", idd=0.0).supply_curve()
    with pytest.raises(ValueError, match="v_off"):
        RFAmp("U1", _net(), inp="IN", out="OUT", vdd="VDD", idd=0.06, v_idd=5.0,
              didd_dv=0.016, v_off=6.0).supply_curve()


def test_project_bias_takes_the_new_figures(tmp_path):
    """``[blocks] ... bias = {...}`` passes v_idd and didd_dv to the amplifier."""
    from quirket import testing
    from quirket.rf import touchstone
    from test_bias_feed import NET, TEST, amp_network  # the same small board

    touchstone.write(amp_network(), tmp_path / "lna.s2p")
    (tmp_path / "b.net").write_text(NET)
    (tmp_path / "quirket.toml").write_text("""
[board]
name = "lna"
netlist = "b.net"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[blocks]
U1 = { touchstone = "lna.s2p", ports = { "1" = "1", "2" = "3" }, bias = { net = "+5V", idd = 0.06, v_idd = 5.0, didd_dv = 0.016, v_on = 4.5 } }
L1 = { covered_by = "U1" }
D1 = { part = "TVS" }
[run]
stop = 1e-6
""")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text(TEST)
    (tmp_path / "o").mkdir()
    s = testing.run(tmp_path / "quirket.toml", tmp_path / "o", "tests/t.py:gain", {})["summary"]
    got = {i["name"]: i["value"] for i in s["results"]}
    assert got["I(+5V)"] == pytest.approx(0.060, rel=1e-4)
    assert abs(got["S21"] - 20.0) < 0.05


class _Draw(Block):
    """A tabulated supply draw on its own (the element under RFAmp's slope model)."""

    P = Analog()
    N = Analog()

    def build(self, b):
        b.iv_load(self.P, self.N, [0.0, 2.0, 5.0], [0.0, 0.012, 0.060])


@needs_ngspice
def test_iv_load_matches_ngspice():
    """Supply ramped 0 to 7 V through 22 ohm into the table (past its last row): the load
    voltage against ngspice's B source with pwl(), 1 mV."""
    c = Circuit("ivload")
    c.add(VSource("VS", p="src", n="GND", pwl=[(0, 0), (1e-6, 7.0)]))
    c.add(Resistor("RS", a="src", b="vdd", value=22.0))
    c.add(_Draw("U1", P="vdd", N="GND"))
    res = c.run(1e-6, max_step=5e-9)
    ref = ngspice.run(c.spice(stop=1e-6, maxstep=5e-9, save=["vdd"]))
    t = np.linspace(0.0, 1e-6, 500)
    ours = np.interp(t, res.v("vdd").t, res.v("vdd").y)
    theirs = np.interp(t, ref["vdd"].t, ref["vdd"].y)
    assert np.max(np.abs(ours - theirs)) < 1e-3
    # and the operating point at 7 V by hand: 0.060 + 0.016 (V - 5) through 22 ohm
    v = (7.0 - 22 * (0.060 - 0.016 * 5.0)) / (1 + 22 * 0.016)
    assert res.v("vdd").y[-1] == pytest.approx(v, abs=1e-6)
