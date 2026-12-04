"""Setup/hold and eye-mask checks (quirket.si) on digital traces with exact answers and on an
analog run of an RGMII transmitter through driver stages into RC loads.
Decision: vault/Milestones/M8-mixed-signal/Decisions/SI - timing checks.md."""

import numpy as np
import pytest

from quirket import Analog, Block, Circuit, Digital
from quirket.blocks import Capacitor, VSource
from quirket.core.waveform import DigitalTrace, Waveform
from quirket.digital import protocols as P
from quirket.digital.protocols.ethernet import mac_frame
from quirket.si import eye_mask, rect_mask, setup_hold, unstable


def test_digital_setup_and_hold_slack_is_exact():
    clk = DigitalTrace([(0, 0), (10e-9, 1), (15e-9, 0), (20e-9, 1), (25e-9, 0)])
    dat = DigitalTrace([(0, 0), (7e-9, 1), (21e-9, 0)])
    r = setup_hold(clk, dat, t_setup=1e-9, t_hold=0.5e-9)
    assert r.edges.tolist() == pytest.approx([10e-9, 20e-9])
    assert r.setup.tolist() == pytest.approx([2e-9, 20e-9 - 1e-9 - 7e-9])
    assert r.hold.tolist() == pytest.approx([21e-9 - 10e-9 - 0.5e-9, 0.5e-9])
    assert not r.violations
    r = setup_hold(clk, dat, t_setup=1e-9, t_hold=1.5e-9)
    assert r.violations == [(pytest.approx(20e-9), "hold", pytest.approx(-0.5e-9))]


def test_x_is_never_valid():
    clk = DigitalTrace([(0, 0), (10e-9, 1)])
    dat = DigitalTrace([(0, 0), (8e-9, "X"), (9.5e-9, 1)])
    r = setup_hold(clk, dat, t_setup=1e-9)
    assert r.worst_setup == pytest.approx(-0.5e-9)


def test_analog_band_and_straddling_edge():
    t = np.array([0, 4, 6, 20]) * 1e-9
    d = Waveform(t, [0, 0, 3.3, 3.3])  # ramps through the band from 4 to 6 ns
    iv = unstable(d, 0.8, 2.0)
    assert iv[0][0] == pytest.approx(4e-9 + 2e-9 * 0.8 / 3.3)
    assert iv[0][1] == pytest.approx(4e-9 + 2e-9 * 2.0 / 3.3)
    clk = DigitalTrace([(0, 0), (5e-9, 1)])
    r = setup_hold(clk, d, vil=0.8, vih=2.0)
    assert r.worst_setup < 0 and r.worst_hold < 0


class Drv(Block):
    A = Digital()
    Y = Analog()
    VCC = Analog()
    GND = Analog()

    def build(self, b):
        self.drv = b.driver(self.Y, self.VCC, self.GND, r_up=50.0, t_rise=0.3e-9)

    @Block.on(A)
    def _a(self, level, t):
        self.drv.set(level)


RG = {"TXC": "txc", "TX_CTL": "txctl", **{f"TXD{k}": f"txd{k}" for k in range(4)}}


def _rgmii_analog():
    c = Circuit("rgmii")
    c.add(VSource("V", p="vcc", n="GND", dc=2.5))
    f = mac_frame(b"\xff" * 6, b"\x02" * 6, 0x0800, bytes(range(46)))
    c.add(P.transactor("rgmii")("T", script=(f,), start_at=10e-9, **RG))
    for role, net in RG.items():
        c.add(Drv(f"D_{role}", A=net, Y=net + "_a", VCC="vcc", GND="GND"))
        c.add(Capacitor(f"C_{role}", a=net + "_a", b="GND", value=5e-12))
    res = c.run(700e-9)
    return res


def test_rgmii_source_synchronous_timing_on_an_analog_run():
    res = _rgmii_analog()
    clk = res.v("txc_a")
    data = [res.v(f"txd{k}_a") for k in range(4)] + [res.v("txctl_a")]
    # data change a quarter period (2 ns) before each clock edge; same drivers and loads, so
    # the band crossings shift alike: setup slack ~ 2 ns minus the time in the band
    r = setup_hold(clk, data, t_setup=1.0e-9, t_hold=1.0e-9, edge="both", vil=0.7, vih=1.7,
                   window=(20e-9, 650e-9))
    assert r.edges.size > 100
    assert not r.violations
    assert 0.5e-9 < r.worst_setup < 1.0e-9
    assert 0.5e-9 < r.worst_hold < 1.0e-9
    r = setup_hold(clk, data, t_setup=2.0e-9, edge="both", vil=0.7, vih=1.7,
                   window=(20e-9, 650e-9))
    assert len(r.violations) > 50
    # eye: nothing inside +-0.5 ns, 0.7..1.7 V around the edges
    m = eye_mask(clk, data[0], rect_mask(-0.5e-9, 0.5e-9, 0.7, 1.7), edge="both",
                 window=(20e-9, 650e-9))
    assert m.passed and m.edges.size > 100
    m = eye_mask(clk, data[0], rect_mask(-2.2e-9, -1.6e-9, 0.7, 1.7), edge="both",
                 window=(20e-9, 650e-9))
    assert not m.passed  # data cross there
