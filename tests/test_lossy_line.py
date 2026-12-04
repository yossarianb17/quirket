"""Lossy, frequency-dependent lines in the transient (quirket.core.lossyline): the passive fit,
the step response of a skin-effect and lossy-dielectric line against the exact answer
(inverse FFT of the closed-form two-port), DC resistance, ngspice on the same network, and
board-style microstrip in a transient.
Decision: vault/Milestones/M8-mixed-signal/Decisions/SI - lossy lines.md."""

import numpy as np
import pytest

from quirket.blocks import Resistor, TransmissionLine, VSource
from quirket.core import lossyline as LL
from quirket.core.circuit import Circuit
from quirket.io import ngspice
from quirket.rf.lines import Microstrip

C0 = 299_792_458.0
needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")


class CausalLine:
    """A causal reference line: skin effect with its internal inductance (Rs (1 + j) sqrt(f))
    and a Djordjevic-Sarkar dielectric (permittivity falling with frequency as the loss
    tangent requires), so its inverse FFT is a true time response."""

    def __init__(self, z0=50.0, eps=3.6, r=2.0, rs=1.5e-3, tan_d=0.0):
        v = C0 / np.sqrt(eps)
        self.l, self.c, self.r, self.rs, self.tan_d = z0 / v, 1 / (z0 * v), r, rs, tan_d

    def series(self, f):
        f = np.asarray(f, float)
        return self.r + self.rs * (1 + 1j) * np.sqrt(f) + 2j * np.pi * f * self.l

    def shunt(self, f):
        w = 2 * np.pi * np.asarray(f, float)
        if not self.tan_d:
            return 1j * w * self.c
        w1, w2, w0 = 2 * np.pi * 1e3, 2 * np.pi * 1e12, 2 * np.pi * 1e9
        k0 = np.log((w2 + 1j * w0) / (w1 + 1j * w0))
        de = self.tan_d / -k0.imag  # loss tangent tan_d at 1 GHz
        return 1j * w * self.c * (1 + de * (np.log((w2 + 1j * w) / (w1 + 1j * w)) - k0.real))

    def zc(self, f):
        return np.sqrt(self.series(f) / self.shunt(f))

    def gamma(self, f):
        g = np.sqrt(self.series(f) * self.shunt(f))
        return np.where(g.real < 0, -g, g)

    def r_dc(self):
        return self.r


def _pulse(tr=200e-12, t_on=1e-9, t_off=6e-9, stop=12e-9):
    """A raised-cosine-edged pulse as PWL corners (both runs use the same corners)."""
    def edge(t, t0):
        x = np.clip((t - t0) / tr, 0, 1)
        return 0.5 - 0.5 * np.cos(np.pi * x)

    te = np.concatenate([[0], np.linspace(t_on, t_on + tr, 25),
                         np.linspace(t_off, t_off + tr, 25), [stop]])
    return te, edge(te, t_on) - edge(te, t_off)


def _exact(model, length, te, ve, t_out, rs=50.0, rl=50.0, window=120e-9, n=2**17):
    """Far-end voltage of source (rs) - line - load (rl) from the closed-form two-port."""
    t = np.arange(n) * (window / n)
    x = np.fft.rfft(np.interp(t, te, ve, right=0.0))
    f = np.fft.rfftfreq(n, t[1])
    f[0] = 1e-3
    gl, zc = model.gamma(f) * length, model.zc(f)
    a, b, c = np.cosh(gl), zc * np.sinh(gl), np.sinh(gl) / zc
    y = np.fft.irfft(x * rl / (a * rl + b + rs * (c * rl + a)), n)
    return np.interp(t_out, t, y)


def _bench(model, length, te, ve):
    c = Circuit("lossy")
    c.add(VSource("VS", p="s", n="GND", pwl=list(zip(te, ve, strict=True))))
    c.add(Resistor("RS", a="s", b="a", value=50.0))
    c.add(TransmissionLine("TL", p1="a", p2="b", length=length, line=model))
    c.add(Resistor("RL", a="b", b="GND", value=50.0))
    return c


def test_fit_is_passive_and_close():
    for m in (CausalLine(), CausalLine(tan_d=0.02), Microstrip(0.3e-3, 0.17e-3, 4.3, 35e-6, 0.02)):
        ft = LL.fit(m)
        assert ft.r0 == m.r_dc()
        assert min(ft.l_inf, ft.c_inf, ft.g0, *ft.r_k, *ft.g_k) >= 0  # every R, L, G, C positive
    ft = LL.fit(CausalLine(tan_d=0.02))
    assert ft.err_z < 0.03 and ft.err_y < 0.01  # a causal model fits closely over the band
    # the lossless part is the line at the top of the band (the dielectric's permittivity has
    # fallen from its 1 GHz value there, as a causal loss requires)
    m, f_top = CausalLine(tan_d=0.02), np.array([LL.F_MAX])
    assert ft.z0 == pytest.approx(abs(m.zc(f_top)[0]), rel=0.02)
    assert ft.delay == pytest.approx(m.gamma(f_top)[0].imag / (2 * np.pi * LL.F_MAX), rel=0.02)


@pytest.mark.parametrize(("rs", "tan_d", "length"), [(1.5e-3, 0.0, 0.3), (1.5e-3, 0.02, 0.3),
                                                     (5e-3, 0.02, 0.5)])
def test_pulse_through_lossy_line_matches_exact(rs, tan_d, length):
    """Skin effect and dielectric loss: the far-end pulse (200 ps edges) within 1 % of its
    height of the inverse FFT of the exact line."""
    m = CausalLine(r=2.0, rs=rs, tan_d=tan_d)
    te, ve = _pulse()
    res = _bench(m, length, te, ve).run(12e-9, reltol=1e-4)
    w = res.v("b")
    t = np.linspace(0, 12e-9, 3001)
    ref = _exact(m, length, te, ve, t)
    err = np.max(np.abs(np.interp(t, w.t, w.y) - ref))
    assert err < 0.01 * ref.max(), err
    # the loss is there: a lossless line would deliver 0.5 V
    assert ref.max() < 0.49


def test_dc_resistance_exact():
    c = Circuit("dc")
    c.add(VSource("VS", p="a", n="GND", dc=1.0))
    c.add(TransmissionLine("TL", p1="a", p2="b", length=0.5, r=4.0, r_skin=2e-3, tan_d=0.02,
                           eps_eff=3.4))
    c.add(Resistor("RL", a="b", b="GND", value=10.0))
    res = c.run(1e-9)
    assert res.v("b").y[-1] == pytest.approx(10.0 / 12.0, rel=1e-6)


@needs_ngspice
def test_network_matches_ngspice():
    """ngspice runs the same fitted network (its SPICE form: R, L, C and T elements)."""
    m = CausalLine(r=2.0, rs=1.5e-3, tan_d=0.02)
    te, ve = _pulse()
    c = _bench(m, 0.2, te, ve)
    res = c.run(12e-9, reltol=1e-5)
    ref = ngspice.run(c.spice(stop=12e-9, options="reltol=1e-5", maxstep=5e-12, save=["b"]))
    t = np.linspace(0, 12e-9, 3001)
    err = np.max(np.abs(np.interp(t, res.v("b").t, res.v("b").y) - np.interp(t, ref["b"].t,
                                                                             ref["b"].y)))
    assert err < 5e-4, err  # 0.07 mV seen


def test_microstrip_runs_in_transient_with_its_delay():
    """A line model that used to be AC-only (microstrip, as board copper) now runs in a
    transient: the edge arrives after the microstrip's delay."""
    ms = Microstrip(0.3e-3, 0.17e-3, 4.3, 35e-6, 0.02)
    te, ve = _pulse(tr=100e-12, stop=6e-9)
    c = _bench(ms, 0.15, te, ve)
    res = c.run(6e-9, line_fmax=10e9)
    t50 = res.v("b").crossings(0.25)[0]
    td = 0.15 * np.sqrt(ms.eps_eff(np.array([2e9]))[0]) / C0
    assert t50 - (1e-9 + 50e-12) == pytest.approx(td, rel=0.05)
