"""Harmonic balance and the device-level circuit envelope against ngspice transients
(decision: vault/Milestones/M6-rf/Decisions/RF - harmonic balance.md)."""

import numpy as np
import pytest

from quirket.core.block import Block
from quirket.core.circuit import Circuit
from quirket.core.elements import PWL, Tones
from quirket.io import ngspice
from quirket.parts.discretes import MMBT3904

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")

F = 10e6
T = 1.0 / F
# Zetex BAT54 card (as tests/test_part_types.py)
BAT54 = {"IS": 649e-9, "N": 1.04, "RS": 2.09, "IKF": 20e-3, "XTI": 2, "EG": 0.58,
         "CJO": 12.4e-12, "M": 0.333, "VJ": 0.35, "FC": 0.5, "BV": 50.0, "IBV": 10e-6,
         "NBV": 1.5, "ISR": 0.0, "TT": 0.0}


class Detector(Block):
    def __init__(self, name, amp=1.5, rs=50.0, cl=1e-9, rl=10e3, **kw):
        self.amp, self.rs, self.cl, self.rl = amp, rs, cl, rl
        super().__init__(name, **kw)

    def build(self, b):
        b.vsource("vin", "GND", Tones([(F, self.amp)]), name="VIN")
        b.resistor("vin", "a", self.rs, name="RS")
        b.junction_diode("a", "k", name="D1", **BAT54)
        b.capacitor("k", "GND", self.cl, name="CL")
        b.resistor("k", "GND", self.rl, name="RL")


class Stage(Block):
    """A common-emitter stage driven into clipping."""

    def __init__(self, name, amp=0.3, **kw):
        self.amp = amp
        super().__init__(name, **kw)

    def build(self, b):
        b.vsource("vcc", "GND", 12.0, name="VCC")
        b.vsource("sig", "GND", Tones([(F, self.amp)]), name="VIN")
        b.resistor("sig", "x", 50, name="RS")
        b.capacitor("x", "bb", 10e-9, name="CIN")
        b.resistor("vcc", "bb", 47e3, name="RB1")
        b.resistor("bb", "GND", 10e3, name="RB2")
        b.resistor("vcc", "c", 1e3, name="RC")
        b.resistor("e", "GND", 220, name="RE")
        b.capacitor("e", "GND", 100e-9, name="CE")
        b.capacitor("c", "GND", 20e-12, name="CC")


def _last_period(ref, stop, t_samples):
    return np.interp(stop - T + t_samples, ref.t, ref.y)


def test_hb_d_matrix_differentiates_a_sine():
    from quirket.core.hb import circulant

    n, w0 = 15, 2 * np.pi * F
    m = np.fft.fftfreq(n, d=1.0 / n)
    D = circulant(1j * w0 * m)
    t = np.arange(n) * T / n
    assert np.allclose(D @ np.sin(3 * w0 * t), 3 * w0 * np.cos(3 * w0 * t), rtol=0, atol=1e-6 * w0)


@needs_ngspice
def test_steady_state_of_a_diode_detector_matches_ngspice():
    c = Circuit("hb_det")
    c.add(Detector("A"))
    r = c.harmonic_balance(F, n_harm=15).steady()
    stop = 60e-6  # six RC time constants: settled
    ref = ngspice.run(c.spice(stop=stop, options="reltol=1e-6", maxstep=1e-9, save=["a", "k"]))
    for net, tol in (("k", 1e-3), ("a", 2e-3)):  # 2.9 V p-p at a
        t, v = r.waveform(net)
        assert np.max(np.abs(v - _last_period(ref[net], stop, t - t[0]))) < tol


@needs_ngspice
def test_steady_state_of_a_clipping_transistor_stage_matches_ngspice():
    c = Circuit("hb_amp")
    c.add(Stage("A"))
    c.add(MMBT3904("Q1", C="c", B="bb", E="e"))
    r = c.harmonic_balance(F, n_harm=25).steady()
    stop = 400e-6
    ref = ngspice.run(c.spice(stop=stop, options="reltol=1e-6", maxstep=2e-9, save=["c", "bb"]))
    t, v = r.waveform("c")
    vr = _last_period(ref["c"], stop, t - t[0])
    assert np.ptp(vr) > 9.0  # driven to both rails
    assert np.max(np.abs(v - vr)) < 0.01 * np.ptp(vr)
    assert r.dc("c")[0] == pytest.approx(vr.mean(), abs=5e-3)


@needs_ngspice
def test_envelope_follows_a_detector_through_amplitude_steps():
    # attack 1 k x 2 nF (20 carrier periods) and decay 20 k x 2 nF: slow against the carrier,
    # as the envelope assumes; the amplitude steps take 10 periods
    amp = PWL([(0, 0.5), (30e-6, 0.5), (31e-6, 2.0), (100e-6, 2.0), (101e-6, 1.0)])
    c = Circuit("hb_env")
    c.add(Detector("A", amp=amp, rs=1e3, cl=2e-9, rl=20e3))
    stop = 200e-6
    ref = ngspice.run(c.spice(stop=stop, options="reltol=1e-6", maxstep=2e-9, save=["k"]))["k"]
    r = c.harmonic_balance(F, n_harm=15).envelope(stop, 0.5e-6, method="gear2")
    errs = []
    for t, x in zip(r.times, r.dc("k"), strict=True):
        if 25e-6 <= t <= stop - T:  # ngspice starts from DC, the envelope from steady state
            errs.append(x - _last_period(ref, t + T, np.linspace(0, T, 50, endpoint=False)).mean())
    errs = np.abs(errs)
    assert np.ptp(r.dc("k")) > 0.9
    assert float(np.sqrt(np.mean(errs ** 2))) < 2e-3
    assert errs.max() < 15e-3


@pytest.mark.parametrize("which", ["detector", "transistor"])
def test_envelope_reusing_the_factorisation_matches_full_newton(which):
    # the chord iteration keeps the true residual, so it lands on the same answer as full
    # Newton (the ngspice-validated reference above) to the Newton tolerance, with far fewer
    # factorisations
    # 5 us ramps: a 1 us step into clipping defeats full Newton at one-period steps too
    steps = [(0, 0.05), (30e-6, 0.05), (35e-6, 0.3), (100e-6, 0.3), (105e-6, 0.1)]

    def circuit():
        c = Circuit("hb_reuse")
        if which == "detector":
            c.add(Detector("A", amp=PWL([(t, 10 * a) for t, a in steps]), rs=1e3, cl=2e-9,
                           rl=20e3))
            return c, "k"
        c.add(Stage("A", amp=PWL(steps)))  # small signal, then into clipping
        c.add(MMBT3904("Q1", C="c", B="bb", E="e"))
        return c, "c"

    runs = {}
    for reuse in (False, True):
        c, net = circuit()
        hb = c.harmonic_balance(F, n_harm=11)
        r = hb.envelope(150e-6, 1e-6, method="gear2", reuse=reuse)
        runs[reuse] = (r, hb.stats["factor"], net)
    (full, f_full, net), (chord, f_chord, _) = runs[False], runs[True]
    assert np.allclose(full.times, chord.times)
    for h in (0, 1):
        a, b = full.amplitude(net, h), chord.amplitude(net, h)
        assert np.max(np.abs(a - b)) < 1e-4 * max(1.0, np.max(np.abs(a)))
    assert f_chord * 2 < f_full


def test_spice_export_of_a_pwl_amplitude_holds_its_last_value():
    src = Tones([(F, PWL([(0, 0.5), (1e-6, 2.0)]))]).spice()
    assert "1000.000001, 2" in src


def test_a_bench_runs_as_an_envelope():
    from quirket.bench import Bench

    b = Bench.from_config("agc", {"envelope": {"f0": 12.288e6, "harmonics": 5, "step": 20e-6}})
    assert b.envelope == {"f0": 12.288e6, "harmonics": 5, "step": 20e-6, "method": "gear2"}
    with pytest.raises(ValueError, match="takes"):
        Bench.from_config("agc", {"envelope": {"speed": 5}})
    c = Circuit("hb_run")
    c.add(Detector("A"))
    r = c.run_envelope(20e-6, F, harmonics=15, step=1e-6)
    assert r.v("k").y[-1] == pytest.approx(1.2013, abs=1e-3)  # steady state, as above
    assert r.carrier.amplitude("a", 1)[-1] > 1.0


def test_a_saved_envelope_run_keeps_its_carrier_harmonics(tmp_path):
    from quirket import results

    c = Circuit("hb_save")
    c.add(Detector("A"))
    r = c.run_envelope(20e-6, F, harmonics=7, step=1e-6)
    saved = results.load(results.save(r, tmp_path / "env.qres"))
    assert saved.f0 == F
    for net in ("a", "k", "vin"):
        live = r.carrier.harmonics(net)[:, 1]
        assert np.allclose(saved.carrier_phasor(net, 1), live, rtol=1e-6, atol=1e-6)
    assert np.allclose(saved.carrier("a", 2).y, r.carrier.amplitude("a", 2), rtol=1e-5, atol=1e-6)
    with pytest.raises(KeyError, match="harmonic 3"):
        saved.carrier("vin", 3)  # a pure sine source: nothing at harmonic 3 to keep
    assert np.allclose(saved.v("k").y, r.v("k").y)


def test_settle_logic_starts_a_run_from_a_state_the_logic_agrees_with():
    # a NAND with both inputs pulled low drives a rail through 1 k into 10 uF: at t = 0 the
    # gate's output (2.3 ns after power-up) has not reached the rail, unless the logic is
    # settled on the DC point first
    from quirket.blocks import Pull, Resistor, VSource
    from quirket.library import bridge_analog_outputs
    from quirket.parts.ti import SN74LVC1G00

    def board():
        c = Circuit("settle")
        c.add(VSource("V1", p="+3V3", n="GND", dc=3.3))
        c.add(SN74LVC1G00("U1", A="IN", B="IN", Y="EN", VCC="+3V3", GND="GND"))
        c.add(Pull("R1", y="IN", rail="GND", level="L", r=10e3))
        c.add(Resistor("R2", a="EN", b="RAIL", r=1e3))
        c.add(Resistor("R3", a="RAIL", b="GND", r=1e6))
        from quirket.blocks import Capacitor
        c.add(Capacitor("C1", a="RAIL", b="GND", c=10e-6))
        bridge_analog_outputs(c)
        return c

    cold = board().run(1e-6, max_step=1e-7).v("RAIL")
    warm = board().run(1e-6, max_step=1e-7, settle_logic=True).v("RAIL")
    assert cold.y[0] < 0.01 and cold.y[-1] < 0.01  # 10 ms to charge
    assert warm.y[0] == pytest.approx(3.3 * 1e6 / 1.001e6, rel=1e-3)
    assert warm.y[-1] == pytest.approx(warm.y[0], rel=1e-4)


def test_the_envelope_carrier_defaults_to_the_strongest_sine_drive():
    from quirket.bench import strongest_sine

    drive = {"IF": {"sine": 12.288e6, "dbm": [[0, -70], [0.05, -30]]},
             "LO": {"sine": 12.289e6, "dbm": 7}, "VCC": 13.8}
    assert strongest_sine(drive) == 12.289e6
    assert strongest_sine({"VCC": 13.8}) is None


def test_an_envelope_refuses_drives_it_would_alias():
    from quirket.bench import check_envelope_drives

    ok = {"IF": {"sine": 12.288e6, "dbm": -30}, "LO": {"sine": 12.289e6, "dbm": 7}}
    check_envelope_drives(ok, 12.289e6, 5, 20e-6, "b")  # 1 kHz off: 2.5 kHz resolvable
    with pytest.raises(ValueError, match="from harmonic"):  # a 45 MHz tone on a 12 MHz carrier
        check_envelope_drives({**ok, "RF": {"sine": 45.1e6, "dbm": -30}}, 12.289e6, 5, 20e-6, "b")
    with pytest.raises(ValueError, match="harmonic 4"):
        check_envelope_drives({"X": {"sine": 4 * 12.289e6, "dbm": 0}}, 12.289e6, 3, 20e-6, "b")
    with pytest.raises(ValueError, match="clock"):
        check_envelope_drives({"CLK": {"clock": 1e6}}, 12.289e6, 5, 20e-6, "b")


def test_batched_devices_give_the_one_at_a_time_solution():
    """The batched device models (quirket.core.batch) and the scalar ones reach the same
    envelope, step for step, on a circuit with a diode and a transistor."""
    from quirket.core.hb import HarmonicBalance

    amp = PWL([(0, 0.5), (3e-6, 0.5), (4e-6, 2.0)])
    out = []
    for batched in (True, False):
        c = Circuit("hb_batch")
        c.add(Detector("A", amp=amp, rs=1e3, cl=2e-9, rl=20e3))
        c.add(Stage("B"))
        c.add(MMBT3904("Q1", C="B.c", B="B.bb", E="B.e"))
        hb = c.harmonic_balance(F, n_harm=9)
        hb = HarmonicBalance(hb.engine, F, 9, batched=batched)
        assert bool(hb.groups) == batched
        r = hb.envelope(8e-6, 1e-6)
        out.append((np.array(r.times), r.samples, hb.stats["newton"]))
    (t1, x1, n1), (t2, x2, n2) = out
    assert np.array_equal(t1, t2) and n1 == n2
    assert np.max(np.abs(x1 - x2)) < 1e-9
