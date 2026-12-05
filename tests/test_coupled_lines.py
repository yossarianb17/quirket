"""Coupled lines (quirket.core.mtline, block CoupledLines): the modal transient against the
inverse FFT of the exact multiconductor solution (near- and far-end crosstalk of a pair and a
three-conductor bus, lossless and lossy), against ngspice's own CPL lossy coupled-line model,
the odd/even pair formulas, DC, and S-parameters of the exact form.
Decision: vault/Milestones/M8-mixed-signal/Decisions/SI - coupled lines.md."""

import math

import numpy as np
import pytest

from quirket import Circuit
from quirket.blocks import CoupledLines, ISource, Resistor, VSource
from quirket.core.mtline import MTLParams
from quirket.io import ngspice

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")
C0 = 299_792_458.0


def _pulse(tr=100e-12, t_on=0.3e-9, stop=8e-9):
    """Raised-cosine step as PWL corners (both forms use the same corners)."""
    te = np.concatenate([[0], np.linspace(t_on, t_on + tr, 25), [stop]])
    x = np.clip((te - t_on) / tr, 0, 1)
    return te, 0.5 - 0.5 * np.cos(np.pi * x)


def _bus(n, line_kw, rs=50.0, rl=50.0, source=None):
    """Conductor 1 driven through rs; every other end in rl (and conductor 1's far end)."""
    c = Circuit("xt")
    pins = {f"A{k}": f"a{k}" for k in range(1, n + 1)} | {f"B{k}": f"b{k}" for k in range(1, n + 1)}
    c.add(CoupledLines("TL", **pins, **line_kw))
    if source is None:
        c.add(ISource("I1", p="GND", n="a1", dc=1.0))  # AC injection point (Norton form)
        c.add(Resistor("RS", a="a1", b="GND", value=rs))
    else:
        c.add(VSource("V1", p="src", n="GND", pwl=list(zip(*source, strict=True))))
        c.add(Resistor("RS", a="src", b="a1", value=rs))
    for k in range(2, n + 1):
        c.add(Resistor(f"RN{k}", a=f"a{k}", b="GND", value=rl))
    for k in range(1, n + 1):
        c.add(Resistor(f"RL{k}", a=f"b{k}", b="GND", value=rl))
    return c


def _exact(n, line_kw, te, ve, nodes, t_out, rs=50.0, rl=50.0, window=60e-9, npts=2**15):
    """Node voltages from the exact AC solution and an inverse FFT (Norton form of the
    source: current v_src / rs into a1, rs to ground)."""
    t = np.arange(npts) * (window / npts)
    x = np.fft.rfft(np.interp(t, te, ve, right=0.0))
    f = np.fft.rfftfreq(npts, t[1])
    f[0] = 1e-3
    c = _bus(n, line_kw, rs, rl)
    ac = c.ac(f, {"a1": 1.0})
    out = {}
    for nd in nodes:
        h = ac.v(nd)
        out[nd] = np.interp(t_out, t, np.fft.irfft(x / rs * h, npts))
    return out


def _step_window(te, ve, stop=8e-9, hold=40e-9):
    """The step held to ``hold`` and brought back down smoothly, so the inverse FFT does
    not wrap; only times before ``stop`` are compared."""
    tail_t = np.linspace(hold, hold + 2e-9, 25)
    tail_v = 0.5 + 0.5 * np.cos(np.pi * (tail_t - hold) / 2e-9)
    return np.concatenate([te[:-1], [hold], tail_t[1:]]), np.concatenate([ve[:-1], [1.0], tail_v[1:]])


def _compare(n, line_kw, nodes, stop=8e-9, max_step=None):
    te, ve = _pulse(stop=stop)
    c = _bus(n, line_kw, source=(te, ve))
    res = c.run(stop, max_step=max_step) if max_step else c.run(stop)
    tt = np.linspace(0, stop, 2001)
    tw, vw = _step_window(te, ve)
    ref = _exact(n, line_kw, tw, vw, nodes, tt)
    return {nd: float(np.max(np.abs(np.interp(tt, res.v(nd).t, res.v(nd).y) - ref[nd])))
            for nd in nodes}, res, ref, tt


def test_pair_formulas_give_back_the_mode_impedances():
    p = MTLParams.pair(40.0, 70.0, 3.0, 3.6)
    zc = p.zc()
    odd = np.linalg.solve(zc, [1.0, -1.0])
    even = np.linalg.solve(zc, [1.0, 1.0])
    assert 1 / odd[0] == pytest.approx(40.0, rel=1e-12)
    assert 1 / even[0] == pytest.approx(70.0, rel=1e-12)
    _w, lm, cm = p.modes()
    delays = sorted(np.sqrt(lm * cm) * C0)
    assert delays == pytest.approx([math.sqrt(3.0), math.sqrt(3.6)], rel=1e-12)
    assert p.c[0, 1] < 0 < p.l[0, 1]


def test_lossless_pair_crosstalk_matches_the_exact_solution():
    """Inhomogeneous pair (odd and even modes at different speeds): near- and far-end
    crosstalk and the through signal within 1 mV of a 1 V step (0.5 V on the line), default
    step (each mode lands a step where an edge arrives)."""
    p = MTLParams.pair(40.0, 70.0, 3.0, 3.6)
    kw = {"l": p.l.tolist(), "c": p.c.tolist(), "length": 0.2}
    err, _res, ref, _tt = _compare(2, kw, ["b1", "a2", "b2"])
    assert max(err.values()) < 1e-3, err  # 0.43 mV seen
    assert np.max(np.abs(ref["b2"])) > 0.02  # there is far-end crosstalk to see


L3 = [[350e-9, 70e-9, 20e-9], [70e-9, 350e-9, 70e-9], [20e-9, 70e-9, 350e-9]]
C3 = [[110e-12, -18e-12, -2e-12], [-18e-12, 120e-12, -18e-12], [-2e-12, -18e-12, 110e-12]]


def test_lossy_bus_with_unequal_resistance_matches_the_exact_solution():
    """Three unequal conductors (modes not orthogonal) with a different resistance on each:
    the modal network plus the lumped remainder, 1 mV at a 4 ps step (100 ps edge), 10 mV
    at the default step."""
    kw = {"l": L3, "c": C3, "length": 0.15, "r": [3.0, 6.0, 4.0]}
    err, *_ = _compare(3, kw, ["b1", "a2", "b2", "b3"], max_step=4e-12)
    assert max(err.values()) < 1e-3, err  # 0.41 mV seen
    err, *_ = _compare(3, kw, ["b1", "a2", "b2", "b3"])
    assert max(err.values()) < 10e-3, err  # 6.3 mV seen: the edge needs steps of rise / 10


def test_skin_effect_bus_matches_the_exact_solution():
    """The same bus with skin effect: the modal skin matrix's off-diagonal part (14 % here) is
    left out; within 8 mV of 0.5 V."""
    kw = {"l": L3, "c": C3, "length": 0.15, "r": 5.0, "r_skin": 1.5e-3}
    assert MTLParams(L3, C3, 5.0, 1.5e-3).modal_loss_coupling == pytest.approx(0.144, abs=0.01)
    err, *_ = _compare(3, kw, ["b1", "a2", "b2", "b3"], max_step=4e-12)
    assert max(err.values()) < 8e-3, err  # 5.8 mV seen


def test_dc_is_the_series_resistance():
    p = MTLParams.pair(40.0, 70.0, 3.0)
    c = Circuit("dc")
    c.add(CoupledLines("TL", A1="a1", A2="a2", B1="b1", B2="b2", l=p.l.tolist(),
                       c=p.c.tolist(), length=0.5, r=[2.0, 4.0]))
    c.add(VSource("V1", p="a1", n="GND", dc=1.0))
    c.add(VSource("V2", p="a2", n="GND", dc=1.0))
    c.add(Resistor("R1", a="b1", b="GND", value=9.0))
    c.add(Resistor("R2", a="b2", b="GND", value=8.0))
    res = c.run(5e-9)
    assert res.v("b1").y[-1] == pytest.approx(9 / 10, rel=1e-6)
    assert res.v("b2").y[-1] == pytest.approx(8 / 10, rel=1e-6)


def test_matched_pair_sparams_have_the_mode_delays():
    """Exact form: a pair driven differentially and terminated in its odd-mode impedance
    shows the odd-mode delay in the phase of S21 (mixed-mode from the single-ended S)."""
    p = MTLParams.pair(45.0, 60.0, 3.0, 3.6)
    c = Circuit("sp")
    c.add(CoupledLines("TL", A1="a1", A2="a2", B1="b1", B2="b2", l=p.l.tolist(),
                       c=p.c.tolist(), length=0.1))
    f = np.array([1e8, 5e8, 1e9])
    s = c.sparams(f, ["a1", "a2", "b1", "b2"], z0=45.0).s
    sdd21 = 0.5 * (s[:, 2, 0] - s[:, 2, 1] - s[:, 3, 0] + s[:, 3, 1])
    want = np.exp(-2j * np.pi * f * 0.1 * math.sqrt(3.0) / C0)
    assert sdd21 == pytest.approx(want, abs=1e-9)


def test_unconnected_or_extra_pins_are_refused():
    p = MTLParams.pair(40.0, 70.0, 3.0)
    c = Circuit("bad")
    c.add(CoupledLines("TL", A1="a1", A2="a2", B1="b1", l=p.l.tolist(), c=p.c.tolist()))
    with pytest.raises(ValueError, match="B2 is not connected"):
        c.run(1e-9)


@needs_ngspice
def test_lossy_pair_matches_ngspice_cpl():
    """ngspice's own lossy coupled-line element (CPL: R, L, G, C matrices) on the same bench,
    an independent implementation: within 15 mV over a 1 V step. CPL is itself 12 mV from the
    exact solution here at a 2 ps step (and worse at finer steps); Quirket at a 5 ps step
    is 0.8 mV from it."""
    p = MTLParams.pair(40.0, 70.0, 3.0, 3.6)
    kw = {"l": p.l.tolist(), "c": p.c.tolist(), "length": 0.25, "r": 8.0}
    te, ve = _pulse(stop=8e-9)
    c = _bus(2, kw, source=(te, ve))
    res = c.run(8e-9, max_step=5e-12)
    pwl = " ".join(f"{t:.12g} {v:.12g}" for t, v in zip(te, ve, strict=True))
    l_, c_ = p.l, p.c
    deck = f"""cpl reference
V1 src 0 PWL({pwl})
RS src a1 50
RN2 a2 0 50
RL1 b1 0 50
RL2 b2 0 50
P1 a1 a2 0 b1 b2 0 LINE1
.model LINE1 CPL R=8 0 8 L={l_[0, 0]:.12g} {l_[0, 1]:.12g} {l_[1, 1]:.12g} G=0 0 0
+ C={c_[0, 0]:.12g} {c_[0, 1]:.12g} {c_[1, 1]:.12g} length=0.25
.tran 2p 8n 0 2p
.end
"""
    ref = ngspice.run(deck)
    tt = np.linspace(0, 8e-9, 2001)
    for nd in ("b1", "a2", "b2"):
        err = np.max(np.abs(np.interp(tt, res.v(nd).t, res.v(nd).y)
                            - np.interp(tt, ref[nd].t, ref[nd].y)))
        assert err < 15e-3, (nd, err)


@needs_ngspice
def test_modal_network_runs_in_ngspice():
    """The transient form written as SPICE (T lines, E and F sources) runs in ngspice to the
    same waveforms (0.5 mV)."""
    p = MTLParams.pair(40.0, 70.0, 3.0, 3.6)
    te, ve = _pulse(stop=6e-9)
    c = _bus(2, {"l": p.l.tolist(), "c": p.c.tolist(), "length": 0.2}, source=(te, ve))
    res = c.run(6e-9)
    ref = ngspice.run(c.spice(stop=6e-9, maxstep=2e-12, save=["b1", "a2", "b2"]))
    tt = np.linspace(0, 6e-9, 1501)
    for nd in ("b1", "a2", "b2"):
        err = np.max(np.abs(np.interp(tt, res.v(nd).t, res.v(nd).y)
                            - np.interp(tt, ref[nd].t, ref[nd].y)))
        assert err < 5e-4, (nd, err)
