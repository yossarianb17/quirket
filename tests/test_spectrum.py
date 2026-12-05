"""Spectra, ACLR and spectral masks (quirket.spectrum): Parseval, a tone's power, the exact
ACLR of a two-tone signal through a cubic (closed form), both sides of a complex envelope,
mask verdicts on a known spectrum, the same ACLR from a diode-clipper transient in Quirket and
in ngspice, and a check's report in a project test's results.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Noise - ACLR and masks.md."""

import math

import numpy as np
import pytest

from quirket import Block, Circuit
from quirket.core.elements import Tones
from quirket.core.waveform import Waveform
from quirket.io import ngspice
from quirket.spectrum import aclr, mask, spectrum

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")


def test_band_powers_add_up_to_the_mean_power():
    fs, n = 100e6, 2**18
    t = np.arange(n) / fs
    rng = np.random.default_rng(1)
    x = 0.3 * np.cos(2 * np.pi * 10.1e6 * t) + 0.01 * rng.standard_normal(n)
    sp = spectrum(x, fs=fs, rbw=10e3)
    assert sp.total == pytest.approx(np.mean(x**2) / 50, rel=1e-3)
    assert sp.rbw == pytest.approx(10e3, rel=0.01)
    # the tone (0.9 mW into 50 ohm) plus the noise in the band
    want = 0.3**2 / 2 / 50 + 1e-4 / 50 * 0.2e6 / (fs / 2)
    assert sp.band_power(10e6, 10.2e6) == pytest.approx(want, rel=1e-3)


def _two_tone_cubic(a=0.5, a3=-0.05, f1=9.9e6, f2=10.1e6, fs=200e6, n=2**18):
    t = np.arange(n) / fs
    x = a * (np.cos(2 * np.pi * f1 * t) + np.cos(2 * np.pi * f2 * t))
    return x + a3 * x**3, fs


def test_aclr_of_a_two_tone_through_a_cubic_is_exact():
    """y = x + a3 x^3 with x = A (cos w1 t + cos w2 t): each tone is A + 9/4 a3 A^3, each
    third-order product 2 w1 - w2 and 2 w2 - w1 is 3/4 a3 A^3. With the tones in the main
    channel and one product in each adjacent channel, ACLR is their power ratio (0.02 dB)."""
    a, a3 = 0.5, -0.05
    y, fs = _two_tone_cubic(a, a3)
    sp = spectrum(y, fs=fs, rbw=5e3)
    rep = aclr(sp, carrier=10e6, channel_bw=0.4e6, offsets=[0.4e6], limit_dbc=-30)
    main = 2 * (a + 9 / 4 * a3 * a**3) ** 2 / 2
    im3 = (3 / 4 * a3 * a**3) ** 2 / 2
    want = 10 * math.log10(im3 / main)
    assert rep.dbc(0.4e6, "lower") == pytest.approx(want, abs=0.02)
    assert rep.dbc(0.4e6, "upper") == pytest.approx(want, abs=0.02)
    assert rep.passed == (want <= -30)
    assert rep.channel_dbm == pytest.approx(10 * math.log10(main / 50 / 1e-3), abs=0.01)
    tight = aclr(sp, 10e6, 0.4e6, [0.4e6], limit_dbc=want - 1)
    assert not tight.passed and tight.worst_margin == pytest.approx(-1, abs=0.03)


def test_complex_envelope_keeps_both_sides():
    fs, n = 20e6, 2**16
    t = np.arange(n) / fs
    x = 1.0 * np.exp(2j * np.pi * 1e6 * t) + 0.1 * np.exp(-2j * np.pi * 3e6 * t)
    sp = spectrum(x, t=t, z=50, center=2.4e9, rbw=10e3)
    assert sp.band_power(2.4e9 + 0.9e6, 2.4e9 + 1.1e6) == pytest.approx(1 / (2 * 50), rel=1e-3)
    assert sp.band_power(2.4e9 - 3.1e6, 2.4e9 - 2.9e6) == pytest.approx(0.01 / (2 * 50), rel=1e-3)
    assert sp.total == pytest.approx((1 + 0.01) / (2 * 50), rel=1e-3)


def test_mask_finds_where_a_spectrum_breaks_it():
    y, fs = _two_tone_cubic()
    sp = spectrum(y, fs=fs, rbw=5e3)
    rep = aclr(sp, 10e6, 0.4e6, [0.4e6])
    im3 = rep.dbc(0.4e6, "upper")
    # a mask 10 dB under the products from 0.25 to 0.6 MHz off: broken at 9.7 and 10.3 MHz
    bad = mask(sp, [(0.25e6, im3 - 10), (0.6e6, im3 - 10)], carrier=10e6, channel_bw=0.4e6,
               rbw=0.1e6)
    assert not bad.passed
    fs_bad = sorted(round(f / 1e5) for f, _lv, _lim in bad.violations)
    assert 97 in fs_bad and 103 in fs_bad
    ok = mask(sp, [(0.25e6, im3 + 3), (0.6e6, im3 + 3)], carrier=10e6, channel_bw=0.4e6,
              rbw=0.1e6)
    assert ok.passed and ok.worst_margin == pytest.approx(3.0, abs=0.1)
    # absolute, at the spectrum's own rbw: a tone reads its full power at its peak (a flat-top
    # window has no scalloping loss; Blackman-Harris reads up to 0.8 dB low between bins)
    tone = (0.5 - 9 / 4 * 0.05 * 0.5**3) ** 2 / 2 / 50
    ft = spectrum(y, fs=fs, rbw=5e3, window="flattop")
    absl = mask(ft, [(0.0, 10.0), (0.15e6, 10.0)], carrier=10e6, ref="dbm", rbw=ft.rbw)
    assert absl.worst_margin == pytest.approx(10 - 10 * math.log10(tone / 1e-3), abs=0.02)


def test_waveform_with_an_adaptive_step_is_resampled():
    fs, n = 50e6, 2**15
    t = np.sort(np.concatenate([np.arange(n) / fs, np.random.default_rng(0).uniform(0, n / fs, 999)]))
    v = 0.2 * np.sin(2 * np.pi * 3e6 * t)
    sp = spectrum(Waveform(t, v, "x"), z=50, rbw=20e3)
    assert sp.band_power(2.9e6, 3.1e6) == pytest.approx(0.2**2 / 2 / 50, rel=2e-3)


class _Clipper(Block):
    """Two-tone source behind 50 ohm into a diode pair: an amplifier compressing softly."""

    def build(self, b):
        tones = Tones([(9.9e6, 0.6), (10.1e6, 0.6)])
        b.vsource("src", "GND", tones, name="VS")
        b.resistor("src", "out", 50.0, name="RS")
        b.resistor("out", "GND", 200.0, name="RL")
        b.diode("out", "GND", i_s=1e-9, n=1.5, name="D1")
        b.diode("GND", "out", i_s=1e-9, n=1.5, name="D2")


@needs_ngspice
def test_aclr_of_a_clipper_matches_ngspice():
    """The same clipper run in Quirket and in ngspice; ACLR of each output, 0.2 dB stated."""
    stop, start = 40e-6, 10e-6
    c = Circuit("clip")
    c.add(_Clipper("X"))
    res = c.run(stop, max_step=2e-9)
    ref = ngspice.run(c.spice(stop=stop, maxstep=2e-9, save=["out"]))

    def rep(w):
        sp = spectrum(w, z=200, rbw=50e3, start=start, fs=250e6)
        return aclr(sp, 10e6, 0.4e6, [0.4e6, 0.8e6])

    a, b = rep(res.v("out")), rep(ref["out"])
    for off in (0.4e6, 0.8e6):
        for side in ("lower", "upper"):
            assert a.dbc(off, side) == pytest.approx(b.dbc(off, side), abs=0.2)
    assert a.dbc(0.4e6, "upper") < -10  # it does compress


def test_report_goes_into_a_test(tmp_path):
    from quirket.testing import Test

    y, fs = _two_tone_cubic()
    rep = aclr(spectrum(y, fs=fs, rbw=5e3), 10e6, 0.4e6, [0.4e6], limit_dbc=-20)
    (tmp_path / "quirket.toml").write_text("")
    t = Test(tmp_path / "quirket.toml", tmp_path)
    assert t.report("ACLR", rep) is rep.passed
    kinds = [i["kind"] for i in t.items]
    assert kinds.count("check") == 1 and "table" in kinds and "curve" in kinds
    num = {i["name"]: i for i in t.items if i["kind"] == "number"}
    assert num["ACLR: worst aclr"]["unit"] == "dBc"
