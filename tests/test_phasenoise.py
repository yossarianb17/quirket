"""Phase noise and jitter (quirket.phasenoise), against closed forms: power-law integrals,
Leeson's formula, the type-2 loop's limits, reciprocal mixing of a flat profile, the
jitter-limited SNR -20 log10(2 pi f sigma) (formula, and an ADC sampling on a jittered bench
clock in the transient), TIE drawn from a profile and measured back.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Noise - phase noise and jitter.md."""

import itertools
import math

import numpy as np
import pytest

from quirket import Circuit
from quirket.bench import waveform
from quirket.blocks import SineSource
from quirket.core.waveform import Waveform
from quirket.digital.sources import Pattern
from quirket.parts.converters import ADC
from quirket.phasenoise import (
    PhaseNoise,
    adc_snr,
    blocker_limit,
    loop_response,
    measure_jitter,
    pll,
    reciprocal_mixing,
    sine_snr,
    snr_jitter,
    tie,
)


def test_power_law_integral_is_exact():
    # -20 dB/decade from -100 dBc/Hz at 1 kHz: L = 1e-10 (f / 1e3)^-2
    pn = PhaseNoise([(1e3, -100), (1e6, -160)], f0=1e9)
    ref = 1e-10 * 1e3 * (1 / 1e3 - 1 / 1e6) * 1e3
    assert pn.integrated(1e3, 1e6) == pytest.approx(ref, rel=1e-12)
    # a -10 dB/decade piece integrates to a logarithm
    pn = PhaseNoise([(1e3, -100), (1e5, -120)])
    assert pn.integrated(1e3, 1e5) == pytest.approx(1e-10 * 1e3 * math.log(100), rel=1e-12)
    # levels held beyond the points: a flat floor, and the first level below the first point
    flat = PhaseNoise([(1e3, -150)])
    assert flat.integrated(10, 1e7) == pytest.approx(1e-15 * (1e7 - 10), rel=1e-12)
    assert float(pn(100)) == pytest.approx(-100.0)
    assert pn.integrated(100, 1e3) == pytest.approx(1e-10 * 900, rel=1e-12)


def test_jitter_of_a_flat_profile():
    pn = PhaseNoise([(1e3, -150)], f0=100e6)
    phi = math.sqrt(2 * 1e-15 * (20e6 - 12e3))
    assert pn.phase_rms(12e3, 20e6) == pytest.approx(phi, rel=1e-12)
    assert pn.jitter(12e3, 20e6) == pytest.approx(phi / (2 * math.pi * 100e6), rel=1e-12)
    assert pn.report(12e3, 20e6, max_jitter=0.33e-12).passed  # 0.318 ps
    assert not pn.report(12e3, 20e6, max_jitter=0.30e-12).passed


def test_multiplying_adds_20logN_and_noises_add_as_power():
    pn = PhaseNoise([(1e3, -120), (1e6, -150)], f0=10e6)
    x = pn.scaled(10)
    assert x.f0 == pytest.approx(100e6)
    assert float(x(1e4)) == pytest.approx(float(pn(1e4)) + 20.0)
    # the same jitter in seconds: phase grows with n, so does f0
    assert x.jitter(1e3, 1e6) == pytest.approx(pn.jitter(1e3, 1e6), rel=1e-12)
    both = pn + pn
    assert float(both(3e4)) == pytest.approx(float(pn(3e4)) + 10 * math.log10(2), abs=1e-9)


def test_leeson_matches_the_formula():
    f0, q, p_dbm, nf, fc = 100e6, 50, 0.0, 6.0, 10e3
    pn = PhaseNoise.leeson(f0, q, p_dbm, nf, fc, f_lo=10, f_hi=10e6)
    for f in (100.0, 1e4, 1e6):
        lin = (10 ** 0.6 * 1.380649e-23 * 290 / (2 * 1e-3) * (1 + (f0 / (2 * q * f)) ** 2)
               * (1 + fc / f))
        # between sample points the table is a power law: within 0.05 dB of the formula
        assert float(pn(f)) == pytest.approx(10 * math.log10(lin), abs=0.05)


def test_pll_follows_the_reference_in_band_and_the_vco_outside():
    ref = PhaseNoise([(10, -130), (1e6, -160)], f0=10e6)
    vco = PhaseNoise([(1e3, -60), (1e7, -150)], f0=1e9)
    out = pll(ref, vco, n=100, f_n=100e3)
    assert float(out(100.0)) == pytest.approx(float(ref.scaled(100)(100.0)), abs=0.05)
    f = np.array([300.0, 3e4, 1e5, 3e5, 3e6])
    h = loop_response(f, 100e3)
    want = 10 * np.log10(10 ** (ref.scaled(100)(f) / 10) * np.abs(h) ** 2
                         + 10 ** (vco(f) / 10) * np.abs(1 - h) ** 2)
    assert out(f) == pytest.approx(want, abs=0.05)  # sampled 10 a decade, power law between
    h = loop_response([1.0, 1e9], 100e3)
    assert abs(h[0]) == pytest.approx(1.0, abs=1e-6)
    assert abs(h[1]) < 1e-3


def test_reciprocal_mixing_of_a_flat_profile():
    lo = PhaseNoise([(1e3, -130)])
    # blocker -20 dBm, LO -130 dBc/Hz flat, 200 kHz channel: -20 - 130 + 53.0 dB
    got = reciprocal_mixing(lo, 1e6, 200e3, -20.0)
    assert got == pytest.approx(-20 - 130 + 10 * math.log10(200e3), abs=1e-9)
    # the limit puts the mixed noise 3 dB rise on a -121 dBm floor
    lim = blocker_limit(lo, 1e6, 200e3, -121.0, rise_db=3.0)
    mixed = reciprocal_mixing(lo, 1e6, 200e3, lim)
    assert 10 * math.log10(10 ** (-12.1) + 10 ** (mixed / 10)) == pytest.approx(-118.0, abs=0.01)
    with pytest.raises(ValueError):
        reciprocal_mixing(lo, 50e3, 200e3, 0.0)


def test_adc_snr_formulas():
    assert snr_jitter(100e6, 1e-12) == pytest.approx(-20 * math.log10(2 * math.pi * 1e-4))
    assert adc_snr(1e6, bits=12) == pytest.approx(6.02 * 12 + 1.76)
    a, b = snr_jitter(200e6, 0.5e-12), 6.02 * 14 + 1.76
    both = -10 * math.log10(10 ** (-a / 10) + 10 ** (-b / 10))
    assert adc_snr(200e6, 0.5e-12, bits=14) == pytest.approx(both)


def test_tie_from_a_profile_has_the_profile_jitter():
    """Many draws: the mean square TIE is the profile's integral over the drawn band (2 %),
    and the drawn spectrum's Welch estimate follows the profile (1 dB averaged)."""
    f0, n = 100e6, 2**14
    pn = PhaseNoise([(1e3, -100), (1e6, -160)], f0=f0)
    ms = np.mean([np.mean(tie(n, f0, f0, phase_noise=pn, seed=s) ** 2) for s in range(400)])
    assert math.sqrt(ms) == pytest.approx(pn.jitter(f0 / n / 2, f0 / 2), rel=0.02)
    from quirket.phasenoise import JitterReport

    edges = np.arange(n) / f0
    est = []
    for s in range(20):
        t_ = tie(n, f0, f0, phase_noise=pn, seed=s)
        est.append(10 ** (JitterReport(edges + t_, t_, f0).phase_noise(1024)(np.array([1e6, 1e7])) / 10))
    got = 10 * np.log10(np.mean(est, axis=0))
    assert got == pytest.approx(pn(np.array([1e6, 1e7])), abs=1.0)


def test_measured_jitter_of_a_bench_clock():
    """White jitter on a bench clock: TIE rms = sigma, period jitter = sqrt(2) sigma,
    cycle-to-cycle = sqrt(6) sigma (3 %, 20 000 edges)."""
    sigma = 50e-12
    pts = waveform({"clock": 10e6, "jitter": sigma, "seed": 2, "rise": 1e-10}, 2e-3)
    t, v = np.array(pts).T
    r = measure_jitter(Waveform(t, v, "clk"))
    assert r.f0 == pytest.approx(10e6, rel=1e-6)
    assert r.rms == pytest.approx(sigma, rel=0.03)
    assert r.period_jitter == pytest.approx(math.sqrt(2) * sigma, rel=0.03)
    assert r.cycle_to_cycle == pytest.approx(math.sqrt(6) * sigma, rel=0.03)
    assert r.passed and not measure_jitter(Waveform(t, v, "clk"), max_rms=40e-12).passed


def test_bench_clock_refuses_jitter_that_crosses_edges():
    with pytest.raises(ValueError, match="edges past each other"):
        waveform({"clock": 100e6, "jitter": 2e-9}, 1e-6)


def test_adc_on_a_jittered_clock_loses_the_predicted_snr():
    """End to end in the transient: a 16-bit ADC clocked by a bench clock with 20 ps rms
    jitter samples a 9.9 MHz sine; its SNR from the codes is the jitter formula combined with
    quantisation, within 1 dB."""
    fs, n, cycles, sigma = 50e6, 4096, 811, 20e-12
    f_in = cycles * fs / n
    pts = waveform({"clock": fs, "jitter": sigma, "seed": 5, "rise": 1e-11,
                    "delay": 0.25 / fs}, (n + 2) / fs)
    rises = [b[0] for a, b in itertools.pairwise(pts) if b[1] > a[1]]
    times, levels = [], []
    for tr in rises:
        times += [tr, tr + 0.5 / fs]
        levels += [1, 0]
    amp = 0.99
    src = SineSource("SIG", p="ain", n="GND", f=f_in, z0=50.0)
    src._params["p_dbm"] = 10 * math.log10((amp / 2) ** 2 / (2 * 50.0 * 1e-3))
    c = Circuit("adc_jitter")
    c.add(src)
    c.add(Pattern("CK", OUT="clk", times=times, levels=levels))
    c.add(ADC("U1", AINP="ain", CLK="clk", bits=16, vref=1.0, span="bipolar"))
    c.run((n + 1) / fs, max_step=0.05 / f_in)
    codes = [s[2] for s in c.blocks["U1"].samples][:n]
    got = sine_snr(codes, fs, f_in)
    want = adc_snr(f_in, sigma, bits=16) + 20 * math.log10(amp)  # signal at -0.09 dBFS
    assert got == pytest.approx(want, abs=1.0)
    assert got < adc_snr(f_in, bits=16) - 10  # the jitter is what limits it
