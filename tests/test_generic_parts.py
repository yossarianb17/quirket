"""Generic LDO, TVS and ESD part types (trial gap: no models for the LDO, TVS or ESD parts).
References: the data sheet figures each type is built from, at stated tolerances. The LDO is
checked against its own defining figures (VOUT, dropout, ground current, EN thresholds,
current limit: 1e-6 relative); the TVS and ESD fits against the breakdown voltage at its test
current (0.5 %), the clamping voltage at the peak pulse current (0.5 %), the leakage at the
stand-off voltage (5 %) and the capacitance at 0 V (1 %)."""

import numpy as np
import pytest

from quirket.blocks import ISource, Resistor, VSource
from quirket.core.circuit import Circuit
from quirket.parts.generic import ESD, LDO, TVS
from quirket.rf.analysis import _engine


def op(c):
    _, index, x = _engine(c, 1e-12)
    return lambda n: 0.0 if n == "GND" else float(x[index[n]])


def ldo_circuit(vin=5.0, r_load=100.0, **kw):
    c = Circuit("ldo")
    c.add(VSource("VIN", p="IN", n="GND", dc=vin))
    c.add(LDO("U1", VIN="IN", GND="GND", VOUT="OUT", **kw))
    c.add(Resistor("RL", "OUT", "GND", r_load))
    return c


FIG = {"vout": 3.3, "vout_tol": 0.02, "v_drop": 0.25, "v_drop_max": 0.4, "i_q": 1e-6,
       "i_q_max": 2.5e-6}


@pytest.mark.parametrize("corner, vout", [("typ", 3.3), ("low", 3.3 * 0.98), ("high", 3.3 * 1.02)])
def test_ldo_regulates_at_each_corner(corner, vout):
    v = op(ldo_circuit(corner=corner, **FIG))
    assert v("OUT") == pytest.approx(vout, rel=1e-6)


@pytest.mark.parametrize("corner, drop", [("typ", 0.25), ("low", 0.4), ("high", 0.25)])
def test_ldo_dropout_at_each_corner(corner, drop):
    v = op(ldo_circuit(vin=3.2, corner=corner, **FIG))
    assert v("OUT") == pytest.approx(3.2 - drop, rel=1e-6)


def test_ldo_draws_load_plus_ground_current():
    c = ldo_circuit(r_load=33.0, **FIG)
    res = c.run(1e-6)
    i_in = -res.i("VIN").y[-1]  # current out of the supply's + terminal
    assert i_in == pytest.approx(3.3 / 33.0 + 1e-6, rel=1e-6)
    res = ldo_circuit(r_load=33.0, corner="low", **FIG).run(1e-6)
    assert -res.i("VIN").y[-1] == pytest.approx(3.3 * 0.98 / 33.0 + 2.5e-6, rel=1e-6)


def test_ldo_enable_thresholds_with_hysteresis():
    c = ldo_circuit(EN="EN", v_en_on=1.2, v_en_off=0.8, **FIG)
    # EN ramps 0 -> 2 V over 2 us, then back to 0 over the next 2 us (1 V per us)
    c.add(VSource("VEN", p="EN", n="GND", pwl=[(0, 0), (2e-6, 2.0), (4e-6, 0.0)]))
    res = c.run(4e-6, max_step=5e-9)
    out, t = res.v("OUT").y, res.v("OUT").t
    on = t[np.argmax(out > 1.65)]
    off = t[np.where(out > 1.65)[0][-1]]
    assert on == pytest.approx(1.2e-6, abs=20e-9)  # EN = 1.2 V rising
    assert off == pytest.approx(2e-6 + 1.2e-6, abs=20e-9)  # EN = 0.8 V falling
    assert out[-1] == pytest.approx(0.0, abs=1e-9)  # off: high impedance into the load


def test_ldo_enable_pull_and_current_limit():
    c = ldo_circuit(EN="EN", en_pull="up", **FIG)  # EN on a net nothing else drives
    assert op(c)("OUT") == pytest.approx(3.3, rel=1e-6)
    c = ldo_circuit(EN="EN", en_pull="down", **FIG)
    assert op(c)("OUT") == pytest.approx(0.0, abs=1e-6)
    res = ldo_circuit(r_load=2.0, i_limit=0.5, **FIG).run(1e-6)
    assert res.v("OUT").y[-1] == pytest.approx(1.0, rel=1e-6)  # 0.5 A into 2 ohm


TVS_FIG = {"v_rwm": 5.0, "v_br_min": 6.4, "v_br_max": 7.0, "i_t": 10e-3, "v_c": 9.2,
           "i_pp": 43.5, "i_r": 5e-6, "c_j": 1e-9}


def clamp_v(cls, current, **kw):
    """Voltage across a TVS with ``current`` pushed into its cathode."""
    c = Circuit("tvs")
    c.add(ISource("I", p="GND", n="X", dc=current))
    c.add(cls("D1", K="X", A="GND", **kw))
    return op(c)("X")


@pytest.mark.parametrize("bidirectional", [False, True])
@pytest.mark.parametrize("corner, v_br", [("typ", 6.7), ("low", 6.4), ("high", 7.0)])
def test_tvs_breakdown_and_clamp_at_each_corner(bidirectional, corner, v_br):
    kw = {**TVS_FIG, "corner": corner, "bidirectional": bidirectional}
    assert clamp_v(TVS, 10e-3, **kw) == pytest.approx(v_br, rel=5e-3)
    assert clamp_v(TVS, 43.5, **kw) == pytest.approx(9.2 * v_br / 7.0, rel=5e-3)
    if bidirectional:  # the same both ways
        assert clamp_v(TVS, -10e-3, **kw) == pytest.approx(-v_br, rel=5e-3)
    else:  # forward: a diode drop
        assert -0.9 < clamp_v(TVS, -10e-3, **kw) < -0.5


def test_tvs_leakage_spread():
    """The low corner leaks the sheet's maximum i_r at v_rwm; typ leaks far less."""
    def leak(corner):
        c = Circuit("tvs")
        c.add(VSource("V", p="K", n="GND", dc=5.0))
        c.add(TVS("D1", K="K", A="GND", corner=corner, **TVS_FIG))
        return -c.run(1e-7).i("V").y[-1]

    assert leak("low") == pytest.approx(5e-6, rel=0.05)
    assert leak("typ") < 1e-8


def cap_at_0v(blk_cls, pins, **kw):
    """Small-signal capacitance at 0 V from the admittance at 1 MHz."""
    c = Circuit("cap")
    c.add(blk_cls("D1", **pins, **kw))
    c.add(Resistor("RB", "X", "GND", 1e12))
    f = 1e6
    y = 1j * 2 * np.pi * f
    ac = c.ac([f], {"X": 1.0})
    z = ac.v("X")[0]
    return (1 / z / y).real


def test_tvs_and_esd_capacitance():
    assert cap_at_0v(TVS, {"K": "X", "A": "GND"}, **TVS_FIG) == pytest.approx(1e-9, rel=0.01)
    bi = {**TVS_FIG, "bidirectional": True}
    assert cap_at_0v(TVS, {"K": "X", "A": "GND"}, **bi) == pytest.approx(1e-9, rel=0.01)
    esd = {"c_io": 0.3e-12, "c_io_max": 0.5e-12}
    assert cap_at_0v(ESD, {"IO": "X", "GND": "GND"}, **esd) == pytest.approx(0.3e-12, rel=0.01)
    assert cap_at_0v(ESD, {"IO": "X", "GND": "GND"}, corner="high", **esd) == pytest.approx(
        0.5e-12, rel=0.01)


def test_esd_steers_to_its_rails():
    """With VCC connected: IO above VCC conducts into VCC (a diode drop), and VCC clamps at
    the breakdown; IO below GND conducts from GND."""
    c = Circuit("esd")
    c.add(VSource("VCC", p="VCC", n="GND", dc=3.3))
    c.add(ISource("I", p="GND", n="IO", dc=10e-3))
    c.add(ESD("U1", IO="IO", GND="GND", VCC="VCC"))
    assert 3.3 + 0.5 < op(c)("IO") < 3.3 + 0.9
    c = Circuit("esd")
    c.add(VSource("VCC", p="VCC", n="GND", dc=3.3))
    c.add(ISource("I", p="IO", n="GND", dc=10e-3))
    c.add(ESD("U1", IO="IO", GND="GND", VCC="VCC"))
    assert -0.9 < op(c)("IO") < -0.5


def test_bad_corner_and_figures_are_refused():
    with pytest.raises(ValueError, match="corner 'max'"):
        op(ldo_circuit(corner="max"))
    with pytest.raises(ValueError, match="v_br"):
        clamp_v(TVS, 1e-3, v_br_min=10.0, v_br_max=10.0, v_c=9.0)


NET = """(export (version "E")
  (components
    (comp (ref "J1") (value "PWR")) (comp (ref "D1") (value "SMBJ5.0A"))
    (comp (ref "U1") (value "XYZ709")) (comp (ref "R1") (value "100k"))
    (comp (ref "D2") (value "ESD9X")) (comp (ref "R2") (value "1k")) (comp (ref "R3") (value "100")))
  (nets
    (net (code "1") (name "+5V") (node (ref "J1") (pin "1")) (node (ref "D1") (pin "1"))
      (node (ref "U1") (pin "2")) (node (ref "R1") (pin "1")))
    (net (code "2") (name "/EN") (node (ref "U1") (pin "4")) (node (ref "R1") (pin "2")))
    (net (code "3") (name "+3V3") (node (ref "U1") (pin "6")) (node (ref "R3") (pin "1")))
    (net (code "4") (name "/BAND") (node (ref "D2") (pin "1")) (node (ref "R2") (pin "1")))
    (net (code "5") (name "GND") (node (ref "J1") (pin "2")) (node (ref "D1") (pin "2"))
      (node (ref "U1") (pin "1")) (node (ref "D2") (pin "2")) (node (ref "R2") (pin "2"))
      (node (ref "R3") (pin "2")))))
"""


def test_a_board_maps_its_power_entry_and_protection_parts(tmp_path):
    """KiCad board: each part picks a generic type in [blocks], its own pin-out, the figures
    of its data sheet, and the corner from a bench."""
    from quirket import project as qp

    (tmp_path / "b.net").write_text(NET)
    (tmp_path / "quirket.toml").write_text("""
[board]
name = "pwr"
netlist = "b.net"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[blocks]
D1 = { part = "TVS", params = { v_rwm = 5.0, v_br_min = 6.4, v_br_max = 7.0, v_c = 9.2, i_pp = 65.2 } }
U1 = { part = "LDO", pins = { GND = "1", VIN = "2", EN = "4", VOUT = "6" }, params = { vout = 3.3, vout_tol = 0.015, v_drop = 0.3 } }
D2 = { part = "ESD", params = { c_io = 0.5e-12 } }
[run]
stop = 1e-6
[bench.low]
[bench.low.params.U1]
corner = "low"
""")
    pr = qp.load(tmp_path)
    pr.build()
    rows = {r.ref: r for r in pr.rows}
    assert {rows[r].rule for r in ("D1", "U1", "D2")} == {"part library"}
    _c, res = pr.run()
    assert res.v("+3V3").y[-1] == pytest.approx(3.3, rel=1e-6)
    pr = qp.load(tmp_path)
    pr.bench_name = "low"
    _c, res = pr.run()
    assert res.v("+3V3").y[-1] == pytest.approx(3.3 * 0.985, rel=1e-6)
    (tmp_path / "quirket.toml").write_text((tmp_path / "quirket.toml").read_text().replace(
        'D2 = { part = "ESD"', 'D2 = { part = "BAT54", pins = { A = "1" }'))
    pr = qp.load(tmp_path)
    pr.build()
    assert "fixed pin numbers" in {r.ref: r for r in pr.rows}["D2"].flag
