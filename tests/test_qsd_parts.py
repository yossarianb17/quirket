"""General pieces added for the third outside-board trial (a quadrature sampling detector):
analog switch and amplifier elements, a sine generator in the transient, the digital side
reading a supply, per-bench assembly options, and the SN74AC74, SN74CBT3253, AD8226, AP2120,
GALI-39 and transformer blocks (vault note "App - outside board trial")."""

import math

import numpy as np
import pytest

from quirket.blocks import Resistor, SineSource, Tie
from quirket.core.block import Analog, Block, Digital, Param
from quirket.core.circuit import Circuit
from quirket.digital import Pattern
from quirket.io import ngspice
from quirket.parts.analog_devices import AD8226
from quirket.parts.coils import Transformer
from quirket.parts.diodes import AP2120
from quirket.parts.minicircuits import GALI39
from quirket.parts.ti import SN74AC74, SN74CBT3253, at_vcc


def ac_gain(c, f, a, b):
    """v(b) / v(a) for a small current pushed into net ``a``."""
    res = c.ac(f, {a: 1.0})
    return res.v(b) / res.v(a)


def sine_amplitude(w, f, t0, t1):
    """Peak amplitude of the ``f`` component of waveform ``w`` over [t0, t1] (least squares)."""
    m = (w.t >= t0) & (w.t <= t1)
    t = w.t[m]
    a = np.column_stack([np.sin(2 * np.pi * f * t), np.cos(2 * np.pi * f * t), np.ones_like(t)])
    c = np.linalg.lstsq(a, w.y[m], rcond=None)[0]
    return float(np.hypot(c[0], c[1]))


def _clock(name, net, f, t_end, init=0):
    n = int(t_end * f * 2)
    return Pattern(name, OUT=net, init=init, times=tuple(k / (2 * f) for k in range(1, n)),
                   levels=tuple(k % 2 for k in range(1, n)))


class Supply(Block):
    v = Param(5.0)

    def build(self, b):
        b.vsource("vcc", "GND", self.v, name="VCC")


# Switch element and sine source ------------------------------------------------------------------
class Chopper(Block):
    """A switch from ``a`` to ``b`` following CTL."""

    CTL = Digital()
    a = Analog()
    b = Analog()

    def build(self, b):
        self.h = b.switch(self.a, self.b, 10.0, r_off=1e6, t_ramp=2e-9)

    def handlers(self):
        yield "CTL", lambda lv, t: self.h.set(1 if lv == 1 else 0)


def _chopper():
    c = Circuit("chop")
    c.add(SineSource("SRC", p="in", n="GND", f=1e6, p_dbm=0.0, z0=50.0))
    c.add(_clock("CK", "ctl", 4e6, 3e-6))
    c.add(Chopper("S1", CTL="ctl", a="in", b="out"))
    c.add(Resistor("RL", a="out", b="GND", r=1e3))
    c.add(Resistor("RC", a="out", b="hold", r=100.0))
    from quirket.blocks import Capacitor

    c.add(Capacitor("CH", a="hold", b="GND", c=1e-9))
    return c


def test_sine_source_power_into_matched_load():
    c = Circuit("sine")
    c.add(SineSource("SRC", p="in", n="GND", f=10e6, p_dbm=-10.0, z0=50.0))
    c.add(Resistor("RL", a="in", b="GND", r=50.0))
    r = c.run(1e-6, record="all")
    v = r.v("in")
    vpk = math.sqrt(2 * 50 * 1e-3 * 10 ** (-10 / 10))  # -10 dBm into 50 ohm, peak volts
    assert sine_amplitude(v, 10e6, 0.2e-6, 1e-6) == pytest.approx(vpk, rel=1e-3)


def test_switch_and_sine_match_ngspice():
    from quirket.compare import tube_error

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    c = _chopper()
    r = c.run(3e-6, record="all", reltol=1e-5, max_step=5e-9)
    ref = ngspice.run(c.spice(stop=3e-6, options="reltol=1e-5", maxstep=0.2e-9,
                              save=["out", "hold"]))
    span = np.ptp(ref["hold"].y)
    assert span > 0.1
    # the held voltage (the switched RC's state) to 0.1 % of its swing
    assert tube_error(r.v("hold"), ref["hold"], 1e-9) < 1e-3 * span
    # the switched node away from the 2 ns switch ramps (each solver samples a ramp its own way)
    t = ref["out"].t
    away = np.abs((t + 62.5e-9) % 125e-9 - 62.5e-9) > 3e-9
    ours = np.interp(t[away], r.v("out").t, r.v("out").y)
    assert np.max(np.abs(ours - ref["out"].y[away])) < 1e-3 * np.ptp(ref["out"].y)


# Amplifier element ----------------------------------------------------------------------------
class Stim(Block):
    def build(self, b):
        b.vsource("vp", "GND", [(0, 2.5), (1e-6, 2.5), (1.1e-6, 2.6), (20e-6, 2.6),
                                (20.1e-6, 2.2), (60e-6, 2.2)], name="VP")
        b.vsource("vn", "GND", 2.5, name="VN")
        b.vsource("ref", "GND", 2.5, name="VREF")
        b.vsource("vcc", "GND", 5.0, name="VCC")
        b.resistor("out", "GND", 10e3, name="RL")


class Amp(Block):
    def build(self, b):
        b.amplifier("vp", "vn", "ref", "out", 20.0, f_pole=100e3, r_out=10.0, hi="vcc",
                    lo="GND", swing_hi=0.1, swing_lo=0.1, i_q=1e-3, name="A1")


def test_amplifier_pole_and_clamps():
    c = Circuit("amp")
    c.add(Stim("s"))
    c.add(Amp("u"))
    r = c.run(60e-6, record="all")
    v = r.v("out")
    # +0.1 V x 20 = 2 V above REF, 4.5 V: inside the 4.9 V limit; single pole time constant
    tau = 1 / (2 * math.pi * 100e3)
    div = 10e3 / 10.01e3  # r_out 10 ohm into 10 kohm to ground
    start, final = 2.5 * div, 4.5 * div
    assert np.interp(19e-6, v.t, v.y) == pytest.approx(final, rel=1e-4)
    # the input ramps over 0.1 us; a single pole lags it by tau
    frac = (np.interp(1.1e-6 + tau, v.t, v.y) - start) / (final - start)
    ramp = 0.1e-6
    want = 1 - (tau / ramp) * (1 - math.exp(-ramp / tau)) * math.exp(-1)
    assert frac == pytest.approx(want, abs=0.01)
    # -0.3 V x 20 = -6 V: held at the low rail plus 0.1 V (less the r_out drop, none here)
    assert v.y[-1] == pytest.approx(0.1, abs=1e-3)


def test_amplifier_matches_ngspice():
    from quirket.compare import tube_error

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    c = Circuit("amp")
    c.add(Stim("s"))
    c.add(Amp("u"))
    r = c.run(60e-6, record="all", reltol=1e-6)
    ref = ngspice.run(c.spice(stop=60e-6, options="reltol=1e-6", maxstep=0.1e-6, save=["out"]))
    assert tube_error(r.v("out"), ref["out"], 0.2e-6) < 2e-3


# Supply probe and SN74AC74 -------------------------------------------------------------------------
def _divider(vcc, f_clk, t_end=2e-6, **params):
    c = Circuit("jc")
    c.add(Supply("s", v=vcc))
    c.add(Tie("T1", y="hi", rail="vcc"))
    c.add(_clock("CK", "clk", f_clk, t_end))
    c.add(SN74AC74("U4", CLR1="hi", D1="fb2", CLK1="clk", PRE1="hi", Q1="fb1", QN1="loq",
                   GND="GND", QN2="fb2", Q2="loi", PRE2="hi", CLK2="clk", D2="fb1", CLR2="hi",
                   VCC="vcc", **params))
    return c, c.run(t_end)


def _period(r, net):
    ev = [t for t, lv in r.d(net).events if lv == 1 and t > 0]
    return float(np.mean(np.diff(ev)))


def test_at_vcc_interpolates_and_holds():
    assert at_vcc(4.15, 3.3, 95e6, 5.0, 125e6) == pytest.approx(110e6)
    assert at_vcc(2.0, 3.3, 95e6, 5.0, 125e6) == 95e6
    assert at_vcc(6.0, 3.3, 95e6, 5.0, 125e6) == 125e6


def test_flip_flops_divide_by_four_in_quadrature():
    c, r = _divider(5.0, 28e6)
    assert c.blocks["U4"].problems() == []
    assert _period(r, "loi") == pytest.approx(4 / 28e6, rel=1e-9)
    # LO_Q lags LO_I by a quarter period
    ri = [t for t, lv in r.d("loi").events if lv == 1 and t > 0]
    rq = [t for t, lv in r.d("loq").events if lv == 1 and t > 0]
    lag = min(tq - ti for ti in ri for tq in rq if tq > ti)
    assert lag == pytest.approx(1 / 28e6, rel=1e-6)
    # timing follows the supply the part reads: CLK to Q 6 ns at 5 V
    first_q = next(t for t, lv in r.d("fb1").events if t > 0)
    assert first_q == pytest.approx(1 / (2 * 28e6) + 6e-9, rel=1e-9)


@pytest.mark.parametrize("late", ["unknown", "old", "new"])
def test_late_input_choice(late):
    # 114 MHz at 5 V: D arrives 0.23 ns inside the setup time, every time it changes
    c, r = _divider(5.0, 114e6, late=late)
    assert any(SN74AC74.LATE[late] in p[2] for p in c.blocks["U4"].problems())
    if late == "unknown":
        # the counter feeds itself, so it cannot recover
        assert r.d("loi").events[-1][1] == "X"
    elif late == "new":
        assert _period(r, "loi") == pytest.approx(4 / 114e6, rel=1e-6)
    else:
        assert _period(r, "loi") == pytest.approx(8 / 114e6, rel=1e-3)


def test_unknown_after_a_late_input_clears_at_the_next_good_edge():
    c = Circuit("ff")
    c.add(Supply("s"))
    c.add(Tie("T1", y="hi", rail="vcc"))
    c.add(Pattern("CK", OUT="clk", init=0, times=(20e-9, 40e-9, 60e-9), levels=(1, 0, 1)))
    c.add(Pattern("DP", OUT="d", init=0, times=(19e-9,), levels=(1,)))
    c.add(SN74AC74("U1", CLR1="hi", D1="d", CLK1="clk", PRE1="hi", Q1="q", GND="GND",
                   PRE2="hi", CLR2="hi", D2="hi", CLK2="hi", VCC="vcc"))
    ev = c.run(100e-9).d("q").events
    assert [lv for t, lv in ev if t > 0] == ["X", 1]


def test_late_must_be_a_known_choice():
    with pytest.raises(ValueError, match="unknown, old, new"):
        SN74AC74("U1", late="maybe")


def test_flip_flops_flag_f_max_and_setup_at_low_supply():
    c, r = _divider(3.3, 114e6, late="old")
    probs = [p[2] for p in c.blocks["U4"].problems()]
    assert any("above f_max 95.0 MHz at 3.30 V" in p for p in probs)
    assert any("before CLK rose (setup 4.50 ns)" in p for p in probs)
    # missed data: the counter no longer divides by four
    assert _period(r, "loi") != pytest.approx(4 / 114e6, rel=1e-3)
    # at 5 V 114 MHz is under f_max, but the loop needs CLK-to-Q 6 ns + setup 3 ns = 9 ns,
    # more than the 8.77 ns period, and a 50 % clock is high for less than t_w 5 ns
    c, r = _divider(5.0, 114e6)
    probs = [p[2] for p in c.blocks["U4"].problems()]
    assert not any("f_max" in p for p in probs)
    assert any("before CLK rose (setup 3.00 ns)" in p for p in probs)
    assert any("CLK high 4.39 ns < t_w 5.00 ns" in p for p in probs)
    c, r = _divider(5.0, 100e6)
    assert c.blocks["U4"].problems() == []
    assert _period(r, "loi") == pytest.approx(4 / 100e6, rel=1e-9)


# SN74CBT3253 ----------------------------------------------------------------------------------------
class MuxBench(Block):
    def build(self, b):
        b.vsource("vcc", "GND", 5.0, name="VCC")
        b.vsource("a", "GND", 1.0, name="VA")
        for k in range(1, 5):
            b.resistor(f"b{k}", "GND", 95.0, name=f"RB{k}")


def test_mux_connects_the_selected_path():
    c = Circuit("mux")
    c.add(MuxBench("m"))
    c.add(Tie("T0", y="lo", rail="GND", level=0))
    c.add(Pattern("PS0", OUT="s0", init=0, times=(1e-6, 2e-6, 3e-6), levels=(1, 0, 1)))
    c.add(Pattern("PS1", OUT="s1", init=0, times=(2e-6,), levels=(1,)))
    c.add(SN74CBT3253("U3", OE1="lo", S1="s1", B4_1="b4", B3_1="b3", B2_1="b2", B1_1="b1",
                      A1="a", GND="GND", S0="s0", OE2="lo", VCC="vcc"))
    r = c.run(4e-6, record="all")
    for k, t in enumerate((0.9e-6, 1.9e-6, 2.9e-6, 3.9e-6), start=1):
        for j in range(1, 5):
            v = r.v(f"b{j}").y[np.argmin(np.abs(r.v(f"b{j}").t - t))]
            assert v == pytest.approx(0.95 if j == k else 0.0, abs=1e-3)
    assert c.blocks["U3"].problems() == []


# AD8226 ----------------------------------------------------------------------------------------------
class InAmpBench(Block):
    rg = Param(2.61e3)
    vd = Param(0.05)

    def build(self, b):
        b.vsource("vcc", "GND", 5.0, name="VCC")
        b.vsource("ref", "GND", 2.5, name="VREF")
        b.vsource("vp", "GND", 2.5 + self.vd / 2, name="VP")
        b.resistor("vp", "inp", 1e3, name="RP")  # inputs draw no current: v(inp) = VP
        b.vsource("inn", "GND", 2.5 - self.vd / 2, name="VN")
        b.resistor("rg1", "rg2", self.rg, name="RG")
        b.resistor("out", "GND", 10e3, name="RL")


def _inamp(rg=2.61e3, vd=0.05):
    c = Circuit("ina")
    c.add(InAmpBench("bench", rg=rg, vd=vd))
    c.add(AD8226("U5", INN="inn", RG1="rg1", RG2="rg2", INP="inp", VNEG="GND", REF="ref",
                 OUT="out", VPOS="vcc"))
    return c


def test_inamp_gain_from_rg_and_output_swing():
    for rg in (49.4e3, 5.49e3, 2.61e3, 499.0):
        g = 1 + 49.4e3 / rg
        vd = 1.0 / g
        r = _inamp(rg, vd).run(1e-3, record="all")
        assert r.v("out").y[-1] - 2.5 == pytest.approx(g * vd, rel=1e-3)
    r = _inamp(2.61e3, 0.5).run(1e-3, record="all")  # wants 2.5 + 9.96 V: held 0.1 V below
    assert r.v("out").y[-1] == pytest.approx(4.9, abs=1e-3)


@pytest.mark.parametrize(("rg", "f3db"), [(5.49e3, 160e3), (499.0, 20e3)])
def test_inamp_bandwidth_follows_gain(rg, f3db):
    """-3 dB bandwidth at G = 10 and 100 against Rev. D Table 2: within 15 %."""
    c = _inamp(rg, 0.0)
    f = np.geomspace(1e3, 2e6, 300)
    h = np.abs(ac_gain(c, f, "inp", "out"))
    g0 = h[0]
    f_bw = f[np.argmax(h < g0 / math.sqrt(2))]
    assert f_bw == pytest.approx(f3db, rel=0.15)


def test_inamp_matches_ngspice():
    from quirket.compare import tube_error

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    c = Circuit("ina")

    class Step(InAmpBench):
        def build(self, b):
            b.vsource("vcc", "GND", 5.0, name="VCC")
            b.vsource("ref", "GND", 2.5, name="VREF")
            b.vsource("inp", "GND", [(0, 2.5), (5e-6, 2.5), (5.1e-6, 2.55), (60e-6, 2.55),
                                     (60.1e-6, 2.3), (120e-6, 2.3)], name="VP")
            b.vsource("inn", "GND", 2.5, name="VN")
            b.resistor("rg1", "rg2", 2.61e3, name="RG")
            b.resistor("out", "GND", 10e3, name="RL")

    c.add(Step("bench"))
    c.add(AD8226("U5", INN="inn", RG1="rg1", RG2="rg2", INP="inp", VNEG="GND", REF="ref",
                 OUT="out", VPOS="vcc"))
    r = c.run(120e-6, record="all", reltol=1e-6)
    ref = ngspice.run(c.spice(stop=120e-6, options="reltol=1e-6", maxstep=0.1e-6,
                              save=["out"]))
    assert tube_error(r.v("out"), ref["out"], 0.2e-6) < 5e-3


# AP2120, GALI-39, transformer ------------------------------------------------------------------------
def test_ap2120_regulates_and_drops_out():
    class Src(Block):
        def build(self, b):
            b.vsource("vin", "GND", [(0, 0.0), (1e-3, 5.0)], name="VIN")
            b.resistor("vout", "GND", 250.0, name="RL")

    c = Circuit("ap2120")
    c.add(Src("s"))
    c.add(AP2120("U7", VIN="vin", VOUT="vout", GND="GND"))
    r = c.run(1e-3, record="all")
    v, vin = r.v("vout"), r.v("vin")
    assert v.y[-1] == pytest.approx(2.5 * 250 / 250.15, rel=1e-5)
    k = np.argmin(np.abs(vin.t - 0.4e-3))  # 2 V in: dropout, 0.2 V below VIN
    assert v.y[k] == pytest.approx((vin.y[k] - 0.2) * 250 / 250.15, rel=1e-4)


def test_gali39_gain_and_bias():
    class Bias(Block):
        def build(self, b):
            b.vsource("v12", "GND", 12.0, name="V12")
            b.resistor("v12", "rfc", 249.0, name="RB")
            b.inductor("rfc", "out", 100e-6, name="RFC")  # the data sheet's test choke
            b.capacitor("in_", "in", 10e-9, name="CIN")
            b.capacitor("out", "out_", 10e-9, name="COUT")

    c = Circuit("gali")
    c.add(Bias("b"))
    c.add(GALI39("U10", IN="in", GND="GND", OUT="out"))
    s = c.sparams([7e6, 14e6, 28e6], ["in_", "out_"])
    s21 = 20 * np.log10(np.abs(s.s[:, 1, 0]))
    assert s21 == pytest.approx(20.8, abs=0.1)
    assert np.all(np.abs(s.s[:, 0, 0]) < 0.05)
    # the data sheet's 249 ohm from 12 V: within 3 % of its recommended 35 mA (the model's Vd
    # slope of 2.9 mV/mA puts it at 34.1 mA), Vd within its 3.1-3.9 V
    r = c.run(10e-6, record="all")
    vd = r.v("out").y[-1]
    i = (12.0 - vd) / 249.0
    assert i == pytest.approx(35e-3, rel=0.03)
    assert vd == pytest.approx(3.5 + 2.9 * (i - 35e-3), abs=1e-4)


def test_transformer_one_to_four_with_centre_tap():
    class Load(Block):
        def build(self, b):
            b.resistor("s1", "s2", 200.0, name="RL")
            b.resistor("ct", "GND", 1e3, name="RCT")

    c = Circuit("xfmr")
    c.add(Load("l"))
    c.add(Transformer("TR1", P1="p", P2="GND", S1="s1", S2="s2", CT="ct", ratio=2.0,
                      l_pri=50e-6, k=0.9999))
    s = c.sparams([7e6, 30e6], ["p"])
    assert np.abs(s.s[:, 0, 0]) == pytest.approx(0.0, abs=0.04)
    # balanced: the halves carry equal and opposite voltages about the tap
    vs1 = ac_gain(c, [7e6], "p", "s1")[0]
    vs2 = ac_gain(c, [7e6], "p", "s2")[0]
    assert abs(vs1 + vs2) < 1e-3 * abs(vs1)


# Library, pin maps and bench assembly options -----------------------------------------------------
def test_library_maps_the_new_parts():
    from quirket.io.kicad import Component
    from quirket.library import LIBRARY, bind_by_number

    for value, name in (("SN74AC74PW", "SN74AC74"), ("SN74CBT3253", "SN74CBT3253"),
                        ("AD8226ARZ-R7", "AD8226"), ("AP2120N-2.5TRG1", "AP2120N-2.5"),
                        ("GALI-39", "GALI-39")):
        comp = Component("U1", value, "", "", "", {}, {})
        assert LIBRARY[name.upper()].matches(comp), value
    blk = bind_by_number(Transformer, "TR1", {"1": "g", "3": "p", "4": "a", "5": "c", "6": "b"},
                         pin_map={"P1": "3", "P2": "1", "S1": "6", "S2": "4", "CT": "5"})[0]
    assert blk._nets == {"P1": "p", "P2": "g", "S1": "b", "S2": "a", "CT": "c"}
    with pytest.raises(ValueError, match="no pin 'X'"):
        bind_by_number(Transformer, "TR1", {}, pin_map={"X": "1"})


def test_bench_blocks_replace_project_entries():
    from quirket.project import bench_blocks_table

    top = {"R29": {"skip": "not fitted"}, "U5": "x.py:Y"}
    got = bench_blocks_table(top, {"R29": "default", "R30": {"skip": "not fitted"}})
    assert got == {"U5": "x.py:Y", "R30": {"skip": "not fitted"}}
    assert top == {"R29": {"skip": "not fitted"}, "U5": "x.py:Y"}


def test_bench_sine_drive_is_a_waveform():
    from quirket.bench import Bench, apply_drives, lanes

    c = Circuit("b")
    c.add(Resistor("R1", a="in", b="GND", r=50.0))
    drive = {"in": {"sine": 5e6, "dbm": 0.0}}
    bench = Bench.from_config("t", {"drive": drive})
    assert lanes(drive, 1e-6)[0]["unit"] == "dBm"
    added = apply_drives(c, bench, 2e-6)
    assert isinstance(c.blocks[added[0]], SineSource)
    r = c.run(2e-6, record="all")
    assert sine_amplitude(r.v("in"), 5e6, 0.4e-6, 2e-6) == pytest.approx(math.sqrt(2 * 50 * 1e-3),
                                                                         rel=1e-3)
    with pytest.raises(ValueError, match="needs dbm"):
        Bench.from_config("t", {"drive": {"in": {"sine": 5e6}}})
    c = Circuit("r")
    c.add(Resistor("R1", a="v", b="out", r=1e3))
    added = apply_drives(c, Bench.from_config("t", {"drive": {"out": {"r": 3e3}, "v": 4.0}}), 1e-6)
    r = c.run(1e-6, record="all")
    assert r.v("out").y[-1] == pytest.approx(3.0, rel=1e-9)
    with pytest.raises(ValueError, match="more than 0"):
        Bench.from_config("t", {"drive": {"out": {"r": 0}}})


def test_spice_names_do_not_collide():
    from quirket.core.circuit import spice_namer

    nm = spice_namer()
    assert nm("Net-(U5-IN-)") == "Net__U5_IN__"
    assert nm("Net-(U5-IN+)") == "Net__U5_IN___2"
    assert nm("a") == "a" and nm("A") == "A_2" and nm("a") == "a"
    assert nm("GND") == "0"
    assert nm.names["Net-(U5-IN+)"] == "Net__U5_IN___2"


def test_spice_element_names_with_spaces():
    from quirket.blocks import VSource

    c = Circuit("sp")
    c.add(VSource("5 V", p="v5", n="GND", dc=5.0))
    c.add(Resistor("R1", a="v5", b="GND", r=1e3))
    c._elaborate()
    line = next(ln for ln in c.spice().splitlines() if ln.startswith("V"))
    assert line.split()[1:3] == ["v5", "0"]
