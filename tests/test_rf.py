"""M6 stage A: networks, Touchstone, AC / S-parameter analysis, line models.

Fast analytic checks run everywhere; scikit-rf comparisons skip when it is not installed. The
full stated-tolerance comparisons are validation/m6_checks.py (vault: M6-rf Runs).
"""

from pathlib import Path

import numpy as np
import pytest

from quirket import Circuit
from quirket.blocks import Capacitor, Diode, Inductor, Resistor, VSource
from quirket.core.block import Analog, Block
from quirket.rf import (
    RLGC,
    LossyLine,
    Microstrip,
    MicrostripLine,
    Network,
    SParams,
    abcd2s,
    lines,
    renormalize_s,
    s2abcd,
    s2y,
    s2z,
    touchstone,
    y2s,
    z2s,
)


class Tl(Block):
    a = Analog()
    b = Analog()

    def __init__(self, name, z0, td, **kw):
        super().__init__(name, **kw)
        self.z0, self.td = z0, td

    def build(self, b):
        b.tline(self.a, "GND", self.b, "GND", self.z0, self.td, name=self.name)


def rand_s(n, nf=4, seed=0):
    rng = np.random.default_rng(seed)
    return 0.3 * (rng.normal(size=(nf, n, n)) + 1j * rng.normal(size=(nf, n, n)))


def test_conversions_round_trip_unequal_references():
    z0 = [50.0, 75.0, 30.0]
    s = rand_s(3)
    assert np.allclose(z2s(s2z(s, z0), z0), s, atol=1e-12)
    assert np.allclose(y2s(s2y(s, z0), z0), s, atol=1e-12)
    s2 = s[:, :2, :2]
    assert np.allclose(abcd2s(s2abcd(s2, [50, 75]), [50, 75]), s2, atol=1e-12)
    back = renormalize_s(renormalize_s(s, z0, 50.0), 50.0, z0)
    assert np.allclose(back, s, atol=1e-12)


def test_series_resistor_s_parameters():
    # series R between 50 ohm ports: S11 = R / (R + 100), S21 = 100 / (R + 100)
    f = np.array([1e6, 1e9])
    c = Circuit("r")
    c.add(Resistor("R1", "P1", "P2", 30.0))
    net = c.sparams(f, ["P1", "P2"], gmin=0.0)
    assert np.allclose(net.s[:, 0, 0], 30 / 130, atol=1e-12)
    assert np.allclose(net.s[:, 1, 0], 100 / 130, atol=1e-12)
    assert net.is_reciprocal()


def test_tline_element_matches_closed_form_and_cascade():
    f = np.linspace(1e6, 5e9, 50)
    c = Circuit("t")
    c.add(Tl("T1", 75.0, 0.3e-9, a="P1", b="P2"))
    q = c.sparams(f, ["P1", "P2"])
    one = lines.ideal(f, 75.0, delay=0.3e-9)
    assert np.allclose(q.s, one.s, atol=1e-9)
    two = one @ one
    assert np.allclose(two.s, lines.ideal(f, 75.0, delay=0.6e-9).s, atol=1e-9)


def test_quarter_wave_transformer_matches_at_f0():
    c = Circuit("qwt")
    c.add(Tl("T1", np.sqrt(5000.0), 0.25e-9, a="P1", b="L"))
    c.add(Resistor("RL", "L", "GND", 100.0))
    s11 = c.sparams([1e9], ["P1"]).s[0, 0, 0]
    assert abs(s11) < 1e-9


def test_lossy_line_block_matches_model_and_dc_resistance():
    f = np.linspace(1e6, 3e9, 40)
    c = Circuit("ll")
    c.add(LossyLine("TL", p1="P1", n1="GND", p2="P2", n2="GND", length=0.2, r=3.0, l=250e-9,
                    c=100e-12, r_skin=1e-4))
    m = RLGC(r=3.0, l=250e-9, c=100e-12, r_skin=1e-4)
    assert np.allclose(c.sparams(f, ["P1", "P2"]).s, m.network(f, 0.2).s, atol=1e-9)
    # DC bias through the line drops r * length
    c = Circuit("bias")
    c.add(VSource("V", "A", "GND", dc=1.0))
    c.add(LossyLine("TL", p1="A", n1="GND", p2="B", n2="GND", length=0.2, r=3.0))
    c.add(Resistor("R", "B", "GND", 9.4))
    r = c.ac([1e6], {"B": 0.0})
    assert r.op("B") == pytest.approx(9.4 / 10.0, rel=1e-9)


def test_element_spanning_rf_and_analog_nets_is_refused():
    """A DC feed through a passive from a held net is a bias feed (tests/test_bias_feed.py);
    a nonlinear part between an RF net and a net no supply holds is still refused."""
    c = Circuit("x")
    c.add(VSource("V", "VCC", "GND", dc=1.0))
    c.add(Resistor("RS", "VCC", "N", 1e3))
    c.add(Diode("D1", "N", "A"))
    c.add(MicrostripLine("M1", p1="A", n1="GND", p2="B", n2="GND"))
    c.add(Resistor("R", "B", "GND", 50.0))
    with pytest.raises(ValueError, match="joins RF nets"):
        c.run(1e-9)


def test_diode_bias_and_small_signal_resistance():
    # Newton must not stop while pnjlim is still limiting the junction (DC was 3 V before).
    c = Circuit("d")
    c.add(VSource("V", "VCC", "GND", dc=3.0))
    c.add(Resistor("R", "VCC", "D", 1e3))
    c.add(Diode("D1", "D", "GND", i_s=1e-14))
    r = c.ac([1e3], {"D": 1.0})
    vd = r.op("D")
    assert 0.6 < vd < 0.75
    i_d = (3.0 - vd) / 1e3
    rd = 0.025852 / (i_d + 1e-14)
    assert abs(r.v("D")[0]) == pytest.approx(1 / (1 / rd + 1e-3), rel=1e-3)


def test_lc_lowpass_cutoff():
    # 3rd-order Butterworth, 1 GHz, 50 ohm: |S21| = -3.01 dB at cutoff
    l_ = 50.0 / (2 * np.pi * 1e9)
    c_ = 2.0 / (50.0 * 2 * np.pi * 1e9)
    c = Circuit("lpf")
    c.add(Inductor("L1", "P1", "M", l_))
    c.add(Capacitor("C1", "M", "GND", c_))
    c.add(Inductor("L2", "M", "P2", l_))
    net = c.sparams([1e9], ["P1", "P2"])
    assert net.s_db(2, 1)[0] == pytest.approx(-10 * np.log10(2), abs=1e-6)


def test_touchstone_round_trip_v1_v2(tmp_path):
    f = np.linspace(1e9, 2e9, 5)
    net = Network(f, rand_s(2, 5, seed=3), 50.0, name="x")
    for fmt in ("ri", "ma", "db"):
        p = touchstone.write(net, tmp_path / "a.s2p", fmt=fmt, unit="ghz")
        assert np.allclose(touchstone.read(p).s, net.s, atol=1e-10)
    n2 = net.renormalized([50.0, 75.0])
    p = touchstone.write(n2, tmp_path / "b.s2p")
    back = touchstone.read(p)
    assert np.allclose(back.z0, [50.0, 75.0]) and np.allclose(back.s, n2.s, atol=1e-10)
    n4 = Network(f, rand_s(4, 5, seed=4), 50.0)
    p = touchstone.write(n4, tmp_path / "c.s4p")
    assert np.allclose(touchstone.read(p).s, n4.s, atol=1e-10)


def test_touchstone_v1_z_normalized_and_noise_block():
    text = """! test
# MHz Z RI R 50
100 1 0  0 0  0 0  1 0
200 1 0  0 0  0 0  1 0
50 1.0 0.5 10 0.3
"""
    net = touchstone.parse(text, 2)
    assert net.f.tolist() == [1e8, 2e8]
    assert np.allclose(net.s, 0.0, atol=1e-12)  # Z = 50 ohm per port, isolated: matched
    assert net.noise == [50, 1.0, 0.5, 10, 0.3]


def test_sparams_block_reproduces_network():
    f = np.linspace(1e9, 3e9, 9)
    net = Network(f, rand_s(3, 9, seed=5), 50.0)
    c = Circuit("blk")
    c.add(SParams("N", net, port1="A", port2="B", port3="C"))
    assert np.allclose(c.sparams(f, ["A", "B", "C"], gmin=0.0).s, net.s, atol=1e-12)


def test_microstrip_pozar_example():
    # Pozar, Microwave Engineering 4th ed., Example 3.7: W/d = 3.081 on er 2.2 is 50 ohm
    d = 1.27e-3
    z, e = Microstrip(3.081 * d, d, 2.2).static()
    assert z == pytest.approx(50.0, rel=0.01)
    assert e == pytest.approx(1.87, rel=0.01)
    w = Microstrip(1e-3, d, 2.2).width_for(50.0)
    assert w / d == pytest.approx(3.081, rel=0.01)


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_against_scikit_rf():
    rf = pytest.importorskip("skrf")
    from skrf.media import MLine

    data = Path(rf.data.__file__).parent
    for name in ("ntwk1.s2p", "tee.s3p", "ring slot measured.s1p"):
        assert np.allclose(touchstone.read(data / name).s, rf.Network(str(data / name)).s,
                           atol=1e-12)
    f = np.linspace(10e6, 20e9, 50)
    fr = rf.Frequency.from_f(f, unit="hz")
    ref = MLine(fr, w=3e-3, h=1.6e-3, t=35e-6, ep_r=4.4, tand=0.0, rough=0.0,
                model="hammerstadjensen", disp="kirschningjansen", diel="frequencyinvariant",
                z0_port=50, compatibility_mode="qucs")
    q = Microstrip(3e-3, 1.6e-3, 4.4, 35e-6)
    assert np.allclose(q.z0(f), ref.z0_characteristic.real, rtol=1e-6)
    assert np.allclose(q.eps_eff(f), ref.ep_reff_f.real, rtol=1e-6)


def test_touchstone_header_pinout():
    """Vendors state which pin each port is on in the header; Quirket reads both common
    spellings (Mini-Circuits RLM and PMA3 files) and nothing from a header without one."""
    from quirket.rf.touchstone import pinout

    assert pinout("MODEL: RLM-63-2W+\nPORT-1= PIN 4,PORT-2= PIN 1.") == {"1": "4", "2": "1"}
    assert pinout("PIN OUT: PORT 1 - PIN 2, PORT 2 - PIN 8, GROUND - PADDLE") == {"1": "2", "2": "8"}
    assert pinout("Created with skrf\nfreq ReS11 ImS11") == {}


def test_qpc6044_matches_its_datasheet_tables():
    """Library QPC6044 against Qorvo's Rev. J p. 2 tables (reference: the datasheet; tolerance
    0.01 dB at each table frequency): insertion loss, RFC-RFx and RFx-RFx isolation, on and
    off return loss; the 2-pin truth table picks the throw."""
    import numpy as np

    from quirket.library import LIBRARY
    from quirket.parts import qorvo as q

    f = q.QPC6044_F
    for on in (1, 4):
        s = q.qpc6044_state(on, f).s
        db = lambda x: -20 * np.log10(np.abs(x))
        off = 2 if on == 1 else 1
        assert np.allclose(db(s[:, on, 0]), q.QPC6044_IL, atol=0.01)
        assert np.allclose(db(s[:, 0, 0]), q.QPC6044_RL_ON, atol=0.01)
        assert np.allclose(db(s[:, off, 0]), q.QPC6044_ISO_C, atol=0.01)
        assert np.allclose(db(s[:, off, on]), q.QPC6044_ISO_X, atol=0.01)
        assert np.allclose(db(s[:, off, off]), q.QPC6044_RL_OFF, atol=0.01)
        assert np.linalg.svd(s, compute_uv=False).max() <= 1 + 1e-9  # passive
    pins = {"22": "C", "14": "A1", "11": "A2", "8": "A3", "5": "A4", "17": "V1", "18": "V2",
            "19": "GND"}
    (sw,) = LIBRARY["QPC6044"].make("U1", pins)
    assert sw.table[(1, 0)] == 1 and sw.table[(0, 0)] == 4 and sw.rf1.net == "A1"
    with pytest.raises(ValueError, match="3-pin"):
        LIBRARY["QPC6044"].make("U1", {**pins, "19": "V3"})
