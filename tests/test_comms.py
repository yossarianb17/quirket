"""Stage E1 comms: patterns, modems, channels, noise, BER and baseband rows in saved runs."""

import numpy as np
import pytest

from quirket.comms import (
    Channel,
    Link,
    Modem,
    available_gain_db,
    ber_theory,
    cascade,
    n0_from_nf,
    passive_nf_db,
    prbs,
    rrc,
)
from quirket.rf import Network


def test_prbs7_period_and_balance():
    b = prbs(7, 254)
    assert np.array_equal(b[:127], b[127:])
    assert b[:127].sum() == 64
    assert not any(np.array_equal(b[:127], np.roll(b[:127], k)) for k in range(1, 127))


def test_rrc_unit_energy_and_nyquist():
    sps = 8
    h = rrc(0.35, sps, 32)
    assert np.sum(h ** 2) == pytest.approx(1.0)
    rc = np.convolve(h, h)
    mid = rc.size // 2
    zeros = rc[mid + sps::sps][:10]
    assert np.max(np.abs(zeros)) < 2e-3


@pytest.mark.parametrize("kind", ["bpsk", "qpsk"])
def test_ideal_link_matches_theory(kind):
    link = Link(Modem(kind), 1e6, n_sym=2048)
    e = np.array([0.0, 4.0, 8.0])
    assert link.semi_analytic(e).ber == pytest.approx(ber_theory(e), rel=3e-3)
    assert link.clean()["evm_db"] < -50


def test_noise_figure_shifts_the_curve():
    e = np.arange(0, 14, 0.25)
    a = Link(Modem("qpsk"), 1e6, n_sym=1024).semi_analytic(e)
    b = Link(Modem("qpsk"), 1e6, n_sym=1024, nf_db=3.0).semi_analytic(e)
    assert b.at_ber(1e-5) - a.at_ber(1e-5) == pytest.approx(3.0, abs=0.01)


def test_delayed_channel_is_found_and_noise_gain_holds():
    ch = Channel.ideal(gain=5.0 * np.exp(0.7j), delay=37.3e-9)
    link = Link(Modem("qpsk", sps=8), 10e6, ch, n_sym=1024)
    c = link.clean()
    assert c["noise_gain"] == pytest.approx(1.0, rel=1e-3)
    assert abs(c["gain"]) == pytest.approx(5.0, rel=1e-2)
    assert c["delay"] == pytest.approx(37.3e-9, abs=0.05 / link.fs)
    assert c["evm_db"] < -50


def test_monte_carlo_agrees_with_semi_analytic():
    link = Link(Modem("qpsk"), 1e6, n_sym=4096)
    mc = link.monte_carlo([4.0], min_errors=300)
    sa = link.semi_analytic([4.0])
    sd = np.sqrt(sa.ber * (1 - sa.ber) / mc.bits)
    assert abs(mc.ber[0] - sa.ber[0]) < 4 * sd[0]


def test_noise_arithmetic():
    f = np.array([1e9])
    s = np.zeros((1, 2, 2))
    s[:, 1, 0] = s[:, 0, 1] = 0.5
    net = Network(f, s)
    assert passive_nf_db(net)[0] == pytest.approx(6.0206, abs=1e-4)
    assert available_gain_db(net)[0] == pytest.approx(-6.0206, abs=1e-4)
    g, nf = cascade([(20.0, 2.0), (-10.0, 10.0)])
    assert g == pytest.approx(10.0)
    assert nf == pytest.approx(10 * np.log10(10 ** 0.2 + (10 - 1) / 100))
    assert n0_from_nf(0.0) == pytest.approx(1.380649e-23 * 290)


def test_baseband_series_saved_and_shown(tmp_path):
    from quirket import Circuit
    from quirket.blocks import Resistor, VSource
    from quirket.results import load, save
    from quirket.viewer.data import ViewerData
    from quirket.viewer.export import static_payload

    c = Circuit("s")
    c.add(VSource("V1", "A", "GND", dc=1.0))
    c.add(Resistor("R1", "A", "GND", 1e3))
    res = c.run(1e-6)
    p = save(res, tmp_path / "s.qres", series={"EVM": ([0.0, 1e-6], [-30.0, -20.0], "dB")})
    back = load(p)
    w, unit = back.series["EVM"]
    assert unit == "dB" and w.at(0.5e-6) == pytest.approx(-25.0)
    data = ViewerData(back)
    row = next(n for n in data.info()["nets"] if n["name"] == "bb:EVM")
    assert row["kind"] == "series" and row["unit"] == "dB"
    assert data.values(0.5e-6)["v"]["bb:EVM"] == pytest.approx(-25.0)
    assert data.wave("bb:EVM", 0, 1e-6)["y"] == [-30.0, -20.0]
    assert static_payload(data)["series"]["nets"] == ["bb:EVM"]
