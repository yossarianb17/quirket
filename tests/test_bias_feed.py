"""DC bias on RF nets (trial gap: a supply could not feed an amplifier biased through its RF
output, so the LNA board ran without its +5 V). A net a supply holds is an AC ground; the
passives between it and the RF nets run on both sides (bias in the transient, the carrier in
the envelope), nonlinear parts on a biased RF net are linearised at the run's bias, and an
RF block's own supply draw stays on the transient side. KiCad and Python boards take the same
path. References: closed forms of each circuit (DC by Ohm's law, the carrier by nodal analysis
at the carrier), and the frequency-domain analysis of the whole circuit at its bias
(``Circuit.sparams``, which never split it), at 1e-6 relative unless stated."""

import math

import numpy as np
import pytest

from quirket.blocks import Capacitor, Inductor, Resistor, VSource
from quirket.core.circuit import Circuit
from quirket.parts.generic import TVS
from quirket.rf import Network, RFAmp, RFLoad, RFSource

F = 1e9
W = 2 * math.pi * F
P_DBM = -10.0
VS = math.sqrt(8 * 50 * 1e-3 * 10 ** (P_DBM / 10))  # the source's open-circuit peak volts


def tee(supply=5.0, pwl=None):
    """IN -C1- X; X -L1- VDD (held by V1, decoupled by C2); X -R1- GND (a DC load); X to a
    50 ohm RF load through C3."""
    c = Circuit("tee")
    c.add(RFSource("SRC", out="IN", f=F, p_dbm=P_DBM))
    c.add(Capacitor("C1", "IN", "X", 100e-12))
    c.add(Inductor("L1", "X", "VDD", 1e-6))
    c.add(VSource("V1", "VDD", "GND", **({"pwl": pwl} if pwl else {"dc": supply})))
    c.add(Capacitor("C2", "VDD", "GND", 1e-9))
    c.add(Resistor("R1", "X", "GND", 1e3))
    c.add(Capacitor("C3", "X", "OUT", 100e-12))
    c.add(RFLoad("LOAD", inp="OUT"))
    return c


def tee_closed_form():
    z = {k: 1 / (1j * W * v) for k, v in (("C1", 100e-12), ("C3", 100e-12))}
    zl = 1j * W * 1e-6
    y_x = 1 / zl + 1 / 1e3 + 1 / (z["C3"] + 50.0)
    z_x = 1 / y_x
    v_x = VS * z_x / (50.0 + z["C1"] + z_x)
    return v_x, v_x * 50.0 / (z["C3"] + 50.0)


def test_supply_feeds_an_rf_net_through_a_choke():
    c = tee()
    res = c.run(1e-6)
    assert res.v("X").y[-1] == pytest.approx(5.0, rel=1e-6)  # the choke is a DC short
    assert -res.i("V1").y[-1] == pytest.approx(5.0 / 1e3, rel=1e-6)  # the bias current
    v_x, v_out = tee_closed_form()
    assert res.rf.phasor("X")[-1] == pytest.approx(v_x, rel=1e-6)
    assert res.rf.phasor("OUT")[-1] == pytest.approx(v_out, rel=1e-6)
    # the frequency-domain analysis of the whole circuit agrees
    s = c.sparams([F], ["IN", "OUT"]).s[0, 1, 0]
    assert abs(s) == pytest.approx(abs(2 * v_out / VS), rel=1e-6)


def test_bias_follows_the_supply_in_time():
    c = tee(pwl=[(0, 0), (1e-6, 0), (2e-6, 5.0)])
    res = c.run(3e-6, max_step=20e-9)
    assert res.v("X").at(0.5e-6) == pytest.approx(0.0, abs=1e-6)
    assert res.v("X").at(1.5e-6) == pytest.approx(2.5, rel=5e-3)  # L1 / R1 = 1 ns behind
    assert res.v("X").y[-1] == pytest.approx(5.0, rel=1e-6)


def amp_network(gain_db=20.0):
    f = np.linspace(0.5e9, 2e9, 16)
    s = np.zeros((f.size, 2, 2), complex)
    s[:, 1, 0] = 10 ** (gain_db / 20)
    s[:, 0, 1] = 0.01
    return Network(f, s)


def amp_on_its_output(ramp=None, tvs=False):
    """An amplifier whose supply is its RF output: +5 V -> L1 -> OUT, OUT -C1- RF_OUT (load)."""
    c = Circuit("amp")
    c.add(RFSource("SRC", out="IN", f=F, p_dbm=P_DBM))
    c.add(RFAmp("U1", amp_network(), inp="IN", out="OUT", vdd="OUT", idd=60e-3, v_on=4.5,
                v_off=2.0))
    c.add(Inductor("L1", "OUT", "VDD", 1e-6))
    c.add(VSource("V1", "VDD", "GND", **({"pwl": ramp} if ramp else {"dc": 5.0})))
    c.add(Capacitor("C2", "VDD", "GND", 1e-9))
    c.add(Capacitor("C1", "OUT", "RF_OUT", 1e-9))
    c.add(RFLoad("LOAD", inp="RF_OUT"))
    if tvs:
        c.add(TVS("D1", K="VDD", A="GND"))
    return c


def test_amplifier_biased_through_its_output():
    c = amp_on_its_output()
    res = c.run(1e-6)
    assert res.v("OUT").y[-1] == pytest.approx(5.0, rel=1e-6)
    assert -res.i("V1").y[-1] == pytest.approx(5.0 / (4.5 / 60e-3), rel=1e-6)  # idd at 5 V
    # the choke (6.3 kohm at 1 GHz) and the 1 nF block barely touch the 20 dB path
    s = c.sparams([F], ["IN", "RF_OUT"]).s[0, 1, 0]
    g = res.rf.gain_db("RF_OUT", "SRC")
    assert g.y[-1] == pytest.approx(20 * math.log10(abs(s)), abs=1e-6)
    assert abs(g.y[-1] - 20.0) < 0.05


def test_amplifier_gain_follows_its_supply_ramp():
    """+5 V ramps 0 to 5 V over 1 us: the amplifier is off below v_off (2 V) and fully on from
    v_on (4.5 V), its S21 moving linearly between (RFAmp)."""
    c = amp_on_its_output(ramp=[(0, 0), (1e-6, 5.0)])
    res = c.run(2e-6, max_step=10e-9)
    g = res.rf.gain_db("RF_OUT", "SRC")
    assert g.at(0.2e-6) == pytest.approx(-40.0, abs=0.1)  # off: s21_off_db
    assert g.at(1.5e-6) == pytest.approx(20.0, abs=0.05)  # on
    t = 0.65e-6  # mid-ramp; the output follows the rail L1 / (75 ohm) = 13 ns behind
    k = (res.v("OUT").at(t) - 2.0) / 2.5
    assert 0.3 < k < 0.7
    on, off = 10.0, 0.01
    assert 10 ** (g.at(t) / 20) == pytest.approx(off + k * (on - off), rel=0.01)


def test_a_tvs_on_the_held_rail_stays_off_the_rf_side():
    """A clamp across the supply sits behind its AC ground: same RF answer, same bias."""
    a, b = amp_on_its_output().run(1e-6), amp_on_its_output(tvs=True).run(1e-6)
    assert b.v("OUT").y[-1] == pytest.approx(5.0, rel=1e-6)
    assert b.rf.phasor("RF_OUT")[-1] == pytest.approx(a.rf.phasor("RF_OUT")[-1], rel=1e-9)


def test_a_diode_on_a_biased_rf_net_is_linearised_at_its_bias():
    """A varactor-like junction from X to ground, reverse biased by the feed: the carrier sees
    its depletion capacitance at -5 V, CJO / (1 + 5 / VJ)^M."""
    c = tee()
    cj0, vj, m = 2e-12, 0.7, 0.5
    from quirket.core.block import Analog, Block

    class Varactor(Block):
        a = Analog(number="1")
        k = Analog(number="2")

        def build(self, b):
            b.junction_diode(self.a, self.k, IS=1e-14, CJO=cj0, VJ=vj, M=m)

    c.add(Varactor("D1", a="GND", k="X"))
    res = c.run(1e-6)
    cj = cj0 / (1 + 5.0 / vj) ** m
    z = {k: 1 / (1j * W * v) for k, v in (("C1", 100e-12), ("C3", 100e-12))}
    y_x = 1 / (1j * W * 1e-6) + 1 / 1e3 + 1 / (z["C3"] + 50.0) + 1j * W * cj
    z_x = 1 / y_x
    v_x = VS * z_x / (50.0 + z["C1"] + z_x)
    assert res.rf.phasor("X")[-1] == pytest.approx(v_x, rel=1e-4)


def test_a_feed_onto_an_unheld_net_is_still_refused():
    c = tee()
    c.add(Resistor("RA", "X", "N", 1e3))  # passive: N joins the RF domain...
    from quirket.blocks import Diode

    c.add(Diode("D9", "N", "M"))  # ...and a junction from it to a net nothing holds
    c.add(Resistor("RM", "M", "GND", 1e3))
    c.add(Resistor("RK", "M", "K", 1e3))
    c.add(VSource("VK", "K", "GND", dc=1.0))
    with pytest.raises(ValueError, match="joins RF nets"):
        c.run(1e-7)


# The same board from KiCad: an LNA biased through its output, a TVS on the supply ----------
NET = """(export (version "E")
  (components
    (comp (ref "J1") (value "SMA")) (comp (ref "J2") (value "SMA")) (comp (ref "J3") (value "PWR"))
    (comp (ref "U1") (value "LNA")) (comp (ref "L1") (value "1u")) (comp (ref "C1") (value "1n"))
    (comp (ref "C2") (value "1n")) (comp (ref "D1") (value "SMF5.0A")))
  (nets
    (net (code "1") (name "/RF_IN") (node (ref "J1") (pin "1")) (node (ref "U1") (pin "1")))
    (net (code "2") (name "/LNA_OUT") (node (ref "U1") (pin "3")) (node (ref "L1") (pin "1"))
      (node (ref "C1") (pin "1")))
    (net (code "3") (name "/RF_OUT") (node (ref "C1") (pin "2")) (node (ref "J2") (pin "1")))
    (net (code "4") (name "+5V") (node (ref "L1") (pin "2")) (node (ref "C2") (pin "1"))
      (node (ref "D1") (pin "1")) (node (ref "J3") (pin "1")))
    (net (code "5") (name "GND") (node (ref "U1") (pin "2")) (node (ref "C2") (pin "2"))
      (node (ref "D1") (pin "2")) (node (ref "J1") (pin "2")) (node (ref "J2") (pin "2"))
      (node (ref "J3") (pin "2")))))
"""

TEST = """
def gain(t):
    b = t.run()
    t.number("S21", b.gain_db("RF_IN", "RF_OUT", 1e9), "dB")
    t.number("V(+5V)", b.v("+5V").y[-1], "V")
    t.number("I(+5V)", -b.i("V5").y[-1], "A")
"""


@pytest.mark.parametrize("u1", [
    'U1 = { touchstone = "lna.s2p", ports = { "1" = "1", "2" = "3" }, bias = { pin = "3", idd = 0.06, v_on = 4.5 } }',
    # the data holds the choke (an eval board's): L1 covered, the gain follows the rail
    ('U1 = { touchstone = "lna.s2p", ports = { "1" = "1", "2" = "3" }, bias = { net = "+5V", idd = 0.06, v_on = 4.5 } }\n'
     'L1 = { covered_by = "U1" }'),
])
def test_kicad_board_runs_with_its_supply(tmp_path, u1):
    from quirket import testing
    from quirket.rf import touchstone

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
""" + u1 + """
D1 = { part = "TVS" }
[run]
stop = 1e-6
""")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text(TEST)
    (tmp_path / "o").mkdir()
    s = testing.run(tmp_path / "quirket.toml", tmp_path / "o", "tests/t.py:gain", {})["summary"]
    got = {i["name"]: i["value"] for i in s["results"]}
    assert got["V(+5V)"] == pytest.approx(5.0, rel=1e-6)
    assert got["I(+5V)"] == pytest.approx(5.0 / (4.5 / 0.06), rel=1e-4)  # idd at 5 V, the TVS off
    assert abs(got["S21"] - 20.0) < 0.05
