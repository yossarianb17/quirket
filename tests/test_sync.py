"""M6 stage E2: phase noise and tracking loops. Gates: validation/m6e2_sync_checks.py."""

import numpy as np
import pytest

from quirket.comms import Link, Modem
from quirket.comms.ber import ber_theory
from quirket.comms.sync import (
    Loop,
    LoopReceiver,
    PhaseNoise,
    ber_gaussian_phase,
    loop_error_transfer,
    pi_gains,
)

MASK = [(1e3, -70.0), (1e4, -80.0), (1e5, -95.0), (1e6, -115.0)]


def test_mask_integral_is_exact_for_power_laws():
    pn = PhaseNoise(MASK)
    f = np.geomspace(1e3, 1e6, 400001)
    num = 2 * np.trapezoid(pn.psd(f), f)
    assert pn.variance(1e3, 1e6) == pytest.approx(num, rel=1e-6)
    # flat below the first point and above the last
    assert pn.l_dbc(10.0) == -70.0 and pn.l_dbc(1e8) == -115.0


def test_generated_phase_has_the_mask_power():
    pn = PhaseNoise(MASK)
    fs, n = 4e6, 1 << 18
    m = 1 << int(np.ceil(np.log2(4 * n)))
    ms = np.mean([np.mean(pn.sample(n, fs, s) ** 2) for s in range(6)])
    assert ms == pytest.approx(pn.variance(fs / m, fs / 2), rel=0.05)


def test_loop_gains_and_error_transfer():
    kp, ki = pi_gains(0.01)
    assert 0 < ki < kp < 0.1
    # second order: no error at DC (phase step) and none for a ramp; no effect far out
    assert abs(loop_error_transfer([1e-5], 1.0, 0.01)[0]) < 1e-4
    assert abs(loop_error_transfer([0.5], 1.0, 0.01)[0]) == pytest.approx(1.0, abs=0.05)


def test_loops_track_offsets_noise_free():
    lk = Link(Modem("qpsk", sps=8), 1e6, n_sym=2048)
    rx = LoopReceiver(lk, carrier=Loop(10e3), timing=Loop(5e3), cfo_hz=2e3, sco_ppm=50,
                      settle=400)
    r = rx.run(None, 1)
    sel = rx.counted()
    assert np.max(np.abs(r.z[sel] - lk.sym[sel])) < 0.05
    # the sample clock drifts 50 ppm x 8 samples per symbol; the timing loop follows it
    assert r.tau[-lk.guard - 1] == pytest.approx(-50e-6 * 8 * (lk.sym.size - lk.guard - 1),
                                                 abs=0.1)
    assert not r.extra["slip"]


def test_carrier_loop_residual_matches_linear_theory():
    lk = Link(Modem("qpsk", sps=8), 1e6, n_sym=4096)
    rx = LoopReceiver(lk, carrier=Loop(10e3), phase_noise=PhaseNoise(MASK))
    sel = rx.counted()
    sel[:400] = False
    v = np.mean([np.mean(np.angle(rx.run(None, s).z[sel] * np.conj(lk.sym[sel])) ** 2)
                 for s in range(6)])
    assert v == pytest.approx(rx.residual_phase_var(), rel=0.1)


def test_gaussian_phase_ber():
    assert ber_gaussian_phase([6.0], 0.0) == pytest.approx(ber_theory([6.0]))
    assert ber_gaussian_phase([6.0], np.radians(10))[0] > ber_theory([6.0])[0]
