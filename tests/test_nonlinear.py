"""Stage C1: memoryless nonlinear blocks and the receive chain with interferers."""

import numpy as np
import pytest

from quirket.comms import ChainLink, Channel, Interferer, Link, Modem, NoiseSource, cascade
from quirket.rf import Compression, Limiter, Polynomial
from quirket.rf.nonlinear import dbm_to_w


def test_compression_hits_its_datasheet_numbers():
    a = Compression(21.0, oip3_dbm=30.0, p1db_dbm=19.1)
    assert a.p == 2.0
    assert a.p1db()[1] == pytest.approx(19.1, abs=1e-6)
    assert a.oip3(-40.0) == pytest.approx(30.0, abs=0.01)
    assert abs(a.g0) == pytest.approx(10 ** (21 / 20))


def test_compression_sharpens_the_knee_when_oip3_is_close_to_p1db():
    a = Compression(19.2, oip3_dbm=26.2, p1db_dbm=17.3)  # 8.9 dB apart: a cubic can't
    assert a.p > 2.0
    assert a.p1db()[1] == pytest.approx(17.3, abs=1e-6)
    assert a.oip3(-40.0) == pytest.approx(26.2, abs=0.01)
    with pytest.raises(ValueError, match="raise p"):
        Compression(19.2, oip3_dbm=26.2, p1db_dbm=17.3, p=2.0)


def test_am_pm_at_p1db():
    a = Compression(20.0, p1db_dbm=15.0, am_pm_deg=5.0)
    pin, _ = a.p1db()
    g = a.gain(np.sqrt(dbm_to_w(pin)))
    assert np.degrees(np.angle(g)) == pytest.approx(5.0, abs=1e-3)


def test_polynomial_envelope_closed_forms():
    a1, a3 = 10.0, -2.0
    poly = Polynomial(a1, a3)
    p = -30.0
    fund, im3 = poly.two_tone(p)
    v2 = 2 * 50 * dbm_to_w(p)  # peak volts squared per tone
    # IM3 amplitude 3/4 a3 V^3 per tone
    assert im3 == pytest.approx(10 * np.log10((0.75 * abs(a3) * v2 ** 1.5) ** 2 / 100 / 1e-3),
                                abs=1e-6)
    assert fund == pytest.approx(10 * np.log10((a1 + 9 / 4 * a3 * v2) ** 2 * v2 / 100 / 1e-3),
                                 abs=1e-3)


def test_limiter_holds_its_level():
    lim = Limiter(0.5, 11.5)
    assert lim.pout_dbm(-20.0) == pytest.approx(-20.5, abs=1e-3)
    out = lim.pout_dbm(np.linspace(15, 35, 21))
    assert out.max() <= 11.5 + 1e-9
    assert out.min() >= 11.0


def test_linear_chain_with_noise_sources_is_friis():
    m = Modem("qpsk", sps=8)
    cl = ChainLink(m, 1e6, [NoiseSource(2.0), Channel.ideal(10.0), NoiseSource(6.0)],
                   n_sym=1024)
    _, nf = cascade([(20, 2.0), (0, 6.0)])
    sa = cl.semi_analytic(cl.p_in_dbm([5.0, 8.0]))
    ref = Link(m, 1e6, nf_db=float(nf), n_sym=1024).semi_analytic(sa.ebn0_db)
    np.testing.assert_allclose(sa.ber, ref.ber, rtol=2e-3)
    assert sa.extra["gain_db"] == pytest.approx([20.0, 20.0], abs=1e-3)


def test_desensitisation_by_a_strong_tone():
    poly = Polynomial(10.0, -2.0)
    m = Modem("qpsk", sps=8, span=48)
    cl = ChainLink(m, 1e6, [poly], [Interferer(6e6, -10.0)], n_sym=256)
    assert cl.fs >= 2 * 3 * 6e6
    v2 = 2 * 50 * dbm_to_w(-10.0)
    assert cl.clean(-70.0)["gain_db"] == pytest.approx(20 * np.log10(10 - 3 * v2), abs=0.01)


def test_two_tone_im3_on_the_carrier_matches_monte_carlo():
    m = Modem("qpsk", sps=8, span=48)
    amp = Compression(20.0, oip3_dbm=25.0, p1db_dbm=15.0)
    cl = ChainLink(m, 1e6, [NoiseSource(2.0), amp, NoiseSource(10.0)],
                   [Interferer(2.3e6, -35.0), Interferer(4.6e6, -35.0, phase=1.0)], n_sym=512)
    p = cl.p_in_dbm([5.0])
    sa = cl.semi_analytic(p)
    assert sa.extra["evm_db"][0] > -40  # the IM3 product lands on the wanted carrier
    mc = cl.monte_carlo(p, min_errors=300)
    z = (mc.ber - sa.ber) / np.sqrt(sa.ber * (1 - sa.ber) / mc.bits)
    assert abs(z[0]) < 4


def test_modulated_interferer_is_band_limited():
    it = Interferer(0.0, 0.0, rs=1e6, alpha=0.25)
    w = it.waveform(1 << 14, 16e6)
    assert np.mean(np.abs(w) ** 2) == pytest.approx(1e-3, rel=1e-9)
    spec = np.abs(np.fft.fft(w)) ** 2
    f = np.abs(np.fft.fftfreq(w.size, 1 / 16e6))
    assert spec[f > 0.63e6].sum() / spec.sum() < 1e-12


def test_measured_noise_agrees_with_propagated_for_one_stage():
    m = Modem("qpsk", sps=8, span=48)
    amp = Compression(20.0, oip3_dbm=25.0, p1db_dbm=15.0)
    cl = ChainLink(m, 1e6, [NoiseSource(2.0), amp, NoiseSource(10.0)],
                   [Interferer(5e6, 0.0)], n_sym=512)
    p = float(cl.p_in_dbm(8.0))
    prop = cl.clean(p)["noise_var"]
    meas = cl.measured_noise_var(p, blocks=16)
    assert meas == pytest.approx(prop, rel=0.05)
    assert "propagate" in cl.semi_analytic([p]).method
    two = ChainLink(m, 1e6, [Limiter(0.3, 0.0), amp], n_sym=256)
    assert "measure" in two.semi_analytic([two.p_in_dbm(8.0)], blocks=2).method
