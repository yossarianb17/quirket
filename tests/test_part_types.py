"""General part types added for the fourth trial board's signal chain (vault note
"Models/Part types for RF signal chains"): JFET and SPICE diode elements against ngspice;
ideal transformer; ferrite cores whose permeability follows the maker's curve; crystals and
two-pole crystal filters; op-amp, audio amplifier, analog switch, JFET and Schottky parts; the
diode-ring mixer against its published conversion loss; schematic notes read on import."""

import math

import numpy as np
import pytest
from scipy.optimize import brentq

from quirket.compare import tube_error
from quirket.core.block import Block
from quirket.core.circuit import Circuit
from quirket.core.devices import JFET, JunctionDiode, Unsupported
from quirket.io import ngspice

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")

JCARD = {"VTO": -3.0, "BETA": 4e-3, "LAMBDA": 0.02, "RD": 5, "RS": 5, "CGS": 5e-12, "CGD": 2.5e-12,
         "PB": 0.8, "IS": 1e-14}
BAT54 = {"IS": 649e-9, "N": 1.04, "RS": 2.09, "IKF": 20e-3, "XTI": 2, "EG": 0.58, "CJO": 12.4e-12,
         "M": 0.381, "VJ": 0.391, "BV": 50, "IBV": 100e-6, "ISR": 431e-9, "NR": 4.99}


# devices ------------------------------------------------------------------------------------
def test_jfet_jacobian_matches_finite_differences():
    j = JFET("J", "d", "g", "s", "d", "s", 1, **{k.lower(): v for k, v in JCARD.items()})
    for vgs, vgd in ((-1.0, -6.0), (-0.5, -0.8), (-2.0, -1.0), (-4.0, -5.0)):
        cd, dg, dd = j.channel(vgs, vgd)
        h = 1e-7
        assert dg == pytest.approx((j.channel(vgs + h, vgd)[0] - cd) / h, rel=1e-4, abs=1e-9)
        assert dd == pytest.approx((j.channel(vgs, vgd + h)[0] - cd) / h, rel=1e-4, abs=1e-9)


def test_unmodelled_device_parameters_are_refused():
    with pytest.raises(Unsupported, match="B=0.8"):
        JFET("J", "d", "g", "s", "d", "s", 1, b=0.8)
    with pytest.raises(Unsupported, match="TT2"):
        JunctionDiode("D", "a", "k", "a", tt2=1e-9)
    JunctionDiode("D", "a", "k", "a", xti=2, eg=0.58, kf=0)  # temperature terms: no effect


class CommonGate(Block):
    def __init__(self, name, polarity=1, **kw):
        self.pol = polarity
        super().__init__(name, **kw)

    def build(self, b):
        s = self.pol
        b.vsource("vdd", "GND", 12.0 * s, name="VDD")
        b.vsource("vin", "GND", [(0, 0), (1e-6, 0), (1.01e-6, 0.2 * s), (3e-6, 0.2 * s)], name="VIN")
        b.resistor("vin", "g", 1e3, name="RG")
        b.resistor("vdd", "d", 470, name="RL")
        b.resistor("s", "GND", 100, name="RSS")
        b.capacitor("d", "GND", 10e-12, name="CL")
        b.jfet("d", "g", "s", polarity=s, name="J1", **JCARD)


@needs_ngspice
@pytest.mark.parametrize("pol", [1, -1])
def test_jfet_matches_ngspice(pol):
    c = Circuit("j")
    c.add(CommonGate("A", polarity=pol))
    r = c.run(3e-6, reltol=1e-5, max_step=5e-9)
    ref = ngspice.run(c.spice(stop=3e-6, options="reltol=1e-5", maxstep=2e-9, save=["d", "s"]))
    for n in ("d", "s"):  # bias and the step response through the channel and gate charge
        assert tube_error(r.v(n), ref[n], 5e-9) < 1e-3


@needs_ngspice
def test_jfet_small_signal_matches_ngspice_ac():
    c = Circuit("j")
    c.add(CommonGate("A"))
    net = c.spice().replace(".end", "IAC 0 s DC 0 AC 1\n.ac dec 5 1e3 500e6\n.end")
    fr, d = ngspice.run_ac(net)
    res = c.ac(fr, {"s": 1.0})
    assert np.max(np.abs(res.v("d") / d["d"] - 1)) < 1e-3


class DiodeSweep(Block):
    def build(self, b):
        b.vsource("vin", "GND", [(0, -60), (1e-3, 2.0)], name="VIN")
        b.resistor("vin", "a", 10, name="R1")
        b.junction_diode("a", "GND", name="D1", **BAT54)


@needs_ngspice
def test_vendor_diode_card_matches_ngspice_through_breakdown():
    # Zetex BAT54 card: breakdown at -50 V, recombination (ISR, NR) and the IKF knee
    c = Circuit("d")
    c.add(DiodeSweep("A"))
    r = c.run(1e-3, reltol=1e-6, max_step=1e-6)
    ref = ngspice.run(c.spice(stop=1e-3, options="reltol=1e-6", maxstep=1e-6, save=["a"]))
    assert float(np.min(ref["a"].y)) == pytest.approx(-52.0, abs=0.5)  # clamped in breakdown (BV 50, NBV, RS)
    assert tube_error(r.v("a"), ref["a"], 2e-6) < 1e-3


class Detector(Block):
    def build(self, b):
        b.vsource("vin", "GND", [(0, 0), (10e-9, 0)] + [(10e-9 + k * 25e-9, 2.0 * (-1) ** k)
                                                     for k in range(1, 80)], name="VIN")
        b.resistor("vin", "a", 50, name="R1")
        b.junction_diode("a", "k", name="D1", **BAT54)
        b.resistor("k", "GND", 1e3, name="RL")
        b.capacitor("k", "GND", 1e-9, name="CL")


@needs_ngspice
def test_diode_charge_matches_ngspice_in_a_detector():
    c = Circuit("d")
    c.add(Detector("A"))
    r = c.run(2e-6, reltol=1e-5, max_step=1e-9)
    ref = ngspice.run(c.spice(stop=2e-6, options="reltol=1e-5", maxstep=1e-9, save=["k", "a"]))
    assert tube_error(r.v("k"), ref["k"], 2e-9) < 1e-3
    assert tube_error(r.v("a"), ref["a"], 2e-9) < 0.01 * 2.0


def test_bat54_part_meets_its_datasheet_forward_voltages():
    from quirket.parts.discretes import BAT54 as Part

    d = JunctionDiode("D", "a", "k", "ai", **{k.lower(): v for k, v in Part.CARD.items()})
    for i_f, vf_max in ((1e-3, 0.32), (10e-3, 0.40), (100e-3, 0.80)):  # DS11005 maxima
        v = 0.0
        v = brentq(lambda x, i_f=i_f: d.current(x)[0] - i_f, 0.0, 1.0)  # junction voltage at i_f
        assert v + i_f * Part.CARD["RS"] < vf_max


# ideal transformer ----------------------------------------------------------------------------
class Xfmr(Block):
    def build(self, b):
        b.vsource("vin", "GND", [(0, 0), (1e-6, 1.0)], name="V1")
        b.resistor("vin", "p", 10, name="R1")
        b.ideal_transformer([("p", "GND"), ("s", "GND"), ("GND", "t")], [1, 2, 3], name="X1")
        b.resistor("s", "GND", 40, name="R2")
        b.resistor("t", "GND", 90, name="R3")


@needs_ngspice
def test_ideal_transformer_turns_and_power_match_ngspice():
    c = Circuit("x")
    c.add(Xfmr("A"))
    r = c.run(2e-6, max_step=1e-8)
    vp = r.v("p").y[-1]
    # each secondary reflects as R / n^2: 40/4 = 10 and 90/9 = 10 in parallel, 5 ohm
    assert vp == pytest.approx(5 / 15, rel=1e-6)
    assert r.v("s").y[-1] == pytest.approx(2 * vp, rel=1e-6)
    assert r.v("t").y[-1] == pytest.approx(-3 * vp, rel=1e-6)  # wound from GND to t
    ref = ngspice.run(c.spice(stop=2e-6, maxstep=1e-8, save=["p", "s", "t"]))
    for n in "pst":
        assert ref[n].y[-1] == pytest.approx(r.v(n).y[-1], abs=1e-6)


# ferrite cores --------------------------------------------------------------------------------
def test_ferrite_fit_follows_the_makers_curve():
    from quirket.parts.ferrite import material

    for name, f_max, tol in (("fair-rite 43", 250e6, 0.035), ("fair-rite 67", 100e6, 0.06)):
        m = material(name)
        _, terms, err = m.fit(f_max)
        assert err < tol
        assert all(d > 0 for d, _, _ in terms)  # passive: every section a positive L, R, C
        f = np.logspace(np.log10(m.table[0][0]), np.log10(f_max), 400)  # between points too
        assert np.max(np.abs(m.mu_fit(f, f_max) / m.mu(f) - 1)) < tol


def test_toroid_on_43_material_has_the_curves_impedance():
    from quirket.parts.coils import ToroidCoil
    from quirket.parts.ferrite import material

    c = Circuit("t")
    c.add(ToroidCoil("L1", a="x", b="GND", turns=10, al=350e-9, material="fair-rite 43",
                     wire_d=0.25e-3, od=9.5e-3, id=4.75e-3, height=3.3e-3, f_ac=1.0))
    f = np.logspace(5, 8.3, 25)
    z = c.ac(f, {"x": 1.0}).v("x")
    rs = c.blocks["L1"].values()["rs"]
    want = 1j * 2 * np.pi * f * 350e-9 / 800 * 100 * material("43").mu(f) + rs
    assert np.max(np.abs(z / want - 1)) < 0.035
    # 45 MHz: mostly loss (mu'' 162 > mu' 75), as the one-frequency fit had it
    k = np.argmin(abs(f - 45e6))
    assert z[k].real > 1.5 * z[k].imag


def test_transformer_on_a_material_steps_up_and_matches_the_one_frequency_fit():
    from quirket.parts.coils import Transformer

    def magnetising(**kw):
        c = Circuit("t")
        c.add(Transformer("T1", P1="p", P2="GND", S1="s", S2="GND", ratio=2.0, turns=5,
                          al=350e-9, **kw))
        c.add(_Load("A"))
        r = c.ac([45e6], {"p": 1.0})
        return r.v("p")[0], r.v("s")[0]

    vp1, _ = magnetising(mu_i=800, mu=(74.9, 162.1), f_core=45e6, k=0.999999)  # coupled L needs k < 1
    vp2, vs2 = magnetising(material="fair-rite 43", k=1.0)
    assert abs(vs2 / vp2) == pytest.approx(2.0, rel=1e-6)  # ideal windings
    assert abs(vp2 / vp1 - 1) < 0.02  # the curve at 45 MHz is the old fit's point


class _Load(Block):
    def build(self, b):
        b.resistor("s", "GND", 200.0, name="RL")


# crystals --------------------------------------------------------------------------------------
def _xtal_z(blk, f):
    c = Circuit("x")
    c.add(blk)
    return c.ac(f, {"a": 1.0}).v("a")


def test_crystal_resonates_at_its_ordered_frequency_with_its_load():
    from quirket.parts.crystals import Crystal

    class Load(Block):
        def build(self, b):
            b.capacitor("m", "GND", 32e-12, name="CL")

    def z_in(rm, f):
        x = Crystal("Y1", p1="a", p2="m", f=12.288e6, cl=32e-12, cm=15e-15, rm=rm, c0=7e-12)
        c = Circuit("x")
        c.add(x)
        c.add(Load("A"))
        return x, c.ac(f, {"a": 1.0}).v("a")

    # 12.288 MHz at 32 pF (CTS MP122): with 32 pF in series the lossless reactance is zero at f
    f = 12.288e6 + np.linspace(-20, 20, 4001)
    _, z = z_in(1e-3, f)
    i = np.flatnonzero(np.diff(np.sign(z.imag)))
    assert i.size == 1 and abs(f[i[0]] - 12.288e6) < 0.05
    # with its ESR the circuit is the BVD network exactly (the zero moves 5.5 Hz, as it should)
    x, z = z_in(35.0, f)
    lm, cm = x.motional()
    assert lm == pytest.approx(1 / ((2 * math.pi * 12.288e6) ** 2 * cm) * (1 + cm / 39e-12),
                               rel=1e-9)
    w = 2 * np.pi * f
    zm = 35.0 + 1j * w * lm + 1 / (1j * w * cm)
    want = 1 / (1 / zm + 1j * w * 7e-12) + 1 / (1j * w * 32e-12)
    assert np.max(np.abs(z / want - 1)) < 1e-5  # the DC shunt on the floating load node


def test_crystal_needs_a_motional_capacitance():
    from quirket.parts.crystals import Crystal, cm_corners

    with pytest.raises(ValueError, match="give cm"):
        Crystal("Y1", p1="a", p2="GND", f=10e6).motional()
    assert cm_corners(3) == pytest.approx((5e-15 / 9, 30e-15 / 9))


def test_crystal_q_is_not_loaded_by_node_leakage():
    from quirket.parts.crystals import Crystal

    # a 10 MHz fundamental, Q = w L / R ~ 1e5: the series resonance's impedance is rm
    x = Crystal("Y1", p1="a", p2="GND", f=10e6, cm=10e-15, rm=10.0, c0=0.0)
    lm, _ = x.motional()
    z = _xtal_z(x, [10e6])
    assert abs(z[0]) == pytest.approx(10.0, rel=1e-4)
    assert 2 * math.pi * 10e6 * lm / 10.0 > 1e5


@needs_ngspice
def test_two_pole_crystal_filter_meets_its_data_sheet_and_ngspice():
    from quirket.parts.crystals import CoupledResonatorFilter

    class Term(Block):
        def build(self, b):
            b.resistor("a", "GND", 650, name="RS")
            b.resistor("o", "GND", 650, name="RL")
            b.capacitor("a", "GND", 4.5e-12, name="CS")  # the data sheet's 650 ohm // 4.5 pF
            b.capacitor("o", "GND", 4.5e-12, name="CL")

    # Golledge GMCF-45 15 kHz two-pole: 650 ohm, 2 dB max, 15 dB at +-25 kHz
    y = CoupledResonatorFilter("Y", IN="a", OUT="o", GND="GND", f0=45.1e6, bw=15e3, il_db=2.0,
                               r_term=650, c_term=4.5e-12)
    c = Circuit("t")
    c.add(Term("A"))
    c.add(y)
    f = 45.1e6 + np.linspace(-30e3, 30e3, 1201)
    zs = 1 / (1 / 650 + 2j * np.pi * f * 4.5e-12)  # 1 A into the source's 650 // 4.5 pF
    g = 20 * np.log10(np.abs(2 * c.ac(f, {"a": 1.0}).v("o") / zs))
    band = f[g >= g.max() - 3.0]
    assert (band[-1] - band[0]) == pytest.approx(15e3, rel=0.01)
    assert (band[-1] + band[0]) / 2 == pytest.approx(45.1e6, abs=50)
    assert g[600] == pytest.approx(-2.0, abs=0.02)
    assert np.interp(45.1e6 + 25e3, f, g) < -15
    net = c.spice().replace(".end", "IAC 0 a DC 0 AC 1\n.ac lin 13 45.07e6 45.13e6\n.end")
    fr, d = ngspice.run_ac(net)
    ours = c.ac(fr, {"a": 1.0}).v("o")
    assert np.max(np.abs(20 * np.log10(np.abs(ours / d["o"])))) < 0.01


# amplifiers and switches -------------------------------------------------------------------------
class Inverting(Block):
    def build(self, b):
        b.vsource("vp", "GND", 8.0, name="VP")
        b.vsource("ref", "GND", 4.0, name="VREF")
        b.resistor("in", "n", 10e3, name="RI")
        b.resistor("n", "o", 100e3, name="RF")
        b.resistor("in", "ref", 50.0, name="RT")  # the input rests at the reference


def test_op_amp_closed_loop_bandwidth_is_its_gbw():
    from quirket.parts.ti import LMC6482

    c = Circuit("o")
    c.add(Inverting("A"))
    c.add(LMC6482("U1", OUTA="o", INNA="n", INPA="ref", VNEG="GND", VPOS="vp"))
    f = np.logspace(2, 6.5, 300)
    r = c.ac(f, {"in": 1.0 / 50})
    g = np.abs(r.v("o") / r.v("in"))
    assert g[0] == pytest.approx(10.0, rel=0.002)  # -RF / RI with a0 = 75 V/mV
    f3 = f[np.argmax(g < g[0] / math.sqrt(2))]
    assert f3 == pytest.approx(1.5e6 / 11, rel=0.05)  # GBW / noise gain
    assert c.run(1e-6).v("o").y[-1] == pytest.approx(4.0, abs=1e-3)  # biased at the reference


def test_lm380_gain_and_quiescent_output():
    from quirket.parts.ti import LM380

    class Src(Block):
        def build(self, b):
            b.vsource("vs", "GND", 18.0, name="VS")
            b.vsource("vin", "GND", [(0, 0), (100e-6, 0), (101e-6, 0.05)], name="VIN")
            b.resistor("o", "GND", 8.0, name="RL")

    c = Circuit("a")
    c.add(Src("A"))
    c.add(LM380("U1", INP="vin", INN="GND", OUT="o", VPOS="vs", GND="GND"))
    r = c.run(200e-6, max_step=1e-6)
    w = r.v("o")
    assert np.interp(90e-6, w.t, w.y) == pytest.approx(9.0, abs=0.01)  # VOUTQ 9.0 V at 18 V
    assert w.y[-1] - 9.0 == pytest.approx(50 * 0.05, rel=0.01)


def test_dg449_follows_its_truth_table():
    from quirket.blocks import VSource
    from quirket.library import bridge_analog_inputs
    from quirket.parts.vishay import DG449

    class Bench(Block):
        def build(self, b):
            b.vsource("v12", "GND", 12.0, name="V12")
            b.vsource("vnc", "GND", 1.0, name="VNC")
            b.vsource("vno", "GND", 2.0, name="VNO")
            b.resistor("com", "GND", 10e3, name="RL")

    c = Circuit("s")
    c.add(Bench("A"))
    c.add(VSource("VIN", p="ctl", n="GND", pwl=[(0, 0), (2e-6, 0), (2.01e-6, 5.0)]))  # a pin
    c.add(DG449("U1", COM="com", NC="vnc", NO="vno", GND="GND", VPOS="v12", VNEG="GND", IN="ctl"))
    bridge_analog_inputs(c)
    r = c.run(4e-6, max_step=10e-9)
    w = r.v("com")
    assert np.interp(1.5e-6, w.t, w.y) == pytest.approx(1.0 * 10e3 / (10e3 + 67), rel=1e-3)
    assert w.y[-1] == pytest.approx(2.0 * 10e3 / (10e3 + 67), rel=1e-3)


def test_j310_corners_stay_inside_the_datasheet_limits():
    from quirket.parts.discretes import J310_CORNERS

    for idss, vto in J310_CORNERS.values():
        assert 24e-3 <= idss <= 60e-3 and -6.5 <= vto <= -2.0
        yfs = 2 * math.sqrt(idss * 10e-3) / abs(vto)  # square law at ID 10 mA
        assert 8e-3 - 1e-4 <= yfs <= 18e-3


# mixer -------------------------------------------------------------------------------------------
@pytest.mark.slow
def test_ade1_ring_matches_the_published_conversion_loss():
    import importlib.util
    from pathlib import Path

    p = Path(__file__).parents[1] / "validation" / "benches" / "fit_ade1.py"
    spec = importlib.util.spec_from_file_location("fit_ade1", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for f_rf, cl in (mod.ADE1_CL_7DBM[0], mod.ADE1_CL_7DBM[4], mod.ADE1_CL_7DBM[6]):
        assert mod.conversion_loss(f_rf * 1e6) == pytest.approx(cl, abs=0.3)


# import --------------------------------------------------------------------------------------------
def test_schematic_notes_go_to_the_part_beside_them():
    from pathlib import Path

    from quirket.io.kicad import schematic_notes

    n = schematic_notes(Path(__file__).parent / "fixtures" / "notes" / "top.kicad_sch")
    assert n["parts"]["T1"] == ["FT37-43: 10T #30 AWG BIFILAR"]  # not the power symbol nearer
    assert n["parts"]["Y1"] == ["CF: 45.100083 MHz"]  # from the sub-sheet
    assert ("GAIN: 27dB", "") in n["sheets"]["top.kicad_sch"]  # far from every part


def test_part_models_state_a_known_confidence():
    from quirket.core.block import CONFIDENCE
    from quirket.parts.crystals import CoupledResonatorFilter, Crystal
    from quirket.parts.discretes import BAT54, MMBFJ310
    from quirket.parts.minicircuits import ADE1
    from quirket.parts.ti import LM380, LMC6482
    from quirket.parts.vishay import DG449

    for cls in (Crystal, CoupledResonatorFilter, MMBFJ310, BAT54, ADE1, LMC6482, LM380, DG449):
        assert cls.confidence in CONFIDENCE, cls.__name__
    assert MMBFJ310("Q1").trust() == "corners"


class _Autotransformer(Block):
    def build(self, b):
        b.vsource("vcc", "GND", 8.0, name="V1")
        b.resistor("vcc", "sup", 10, name="R1")
        b.capacitor("sup", "GND", 1e-7, name="C1")
        b.resistor("col", "GND", 200, name="R2")
        b.capacitor("tap", "out", 1e-8, name="C2")
        b.resistor("out", "GND", 50, name="R3")


def test_transformer_on_a_material_with_leakage_runs_in_time():
    # a bifilar autotransformer (collector, tap, supply): the fitted core network must stay
    # well conditioned (no extreme sections) so the transient starts from its DC point
    from quirket.parts.coils import Transformer
    from quirket.parts.ferrite import material

    _, terms, _ = material("43").fit(250e6)
    assert len(terms) <= 24
    c = Circuit("t")
    c.add(_Autotransformer("A"))
    c.add(Transformer("T1", P1="col", P2="tap", S1="tap", S2="sup", ratio=1.0, turns=5,
                      al=350e-9, k=0.99, material="fair-rite 43"))
    w = c.run(1e-6, max_step=1e-9).v("tap")
    assert np.all(np.isfinite(w.y))
    assert np.max(np.abs(w.y - 8 * 200 / 210)) < 1e-3  # the DC point, held


def test_a_matched_pair_joined_by_its_capacitor_meets_the_pairs_data_sheet():
    from quirket.parts.crystals import CoupledResonatorFilter

    class Pair(Block):
        def build(self, b):
            for n in ("a", "o"):
                b.resistor(n, "GND", 650, name=f"R{n}")
                b.capacitor(n, "GND", 4.5e-12, name=f"C{n}")
            b.capacitor("j", "GND", 13e-12, name="CJ")  # the board's joining capacitor

    kw = {"f0": 45.1e6, "bw": 15e3, "il_db": 2.0, "r_term": 650, "c_term": 4.5e-12, "c_join": 13e-12}
    c = Circuit("p")
    c.add(Pair("A"))
    c.add(CoupledResonatorFilter("Y1", IN="a", OUT="j", GND="GND", **kw))
    c.add(CoupledResonatorFilter("Y2", IN="o", OUT="j", GND="GND", **kw))
    f = 45.1e6 + np.linspace(-30e3, 30e3, 1201)
    zs = 1 / (1 / 650 + 2j * np.pi * f * 4.5e-12)
    g = 20 * np.log10(np.abs(2 * c.ac(f, {"a": 1.0}).v("o") / zs))
    band = f[g >= g.max() - 3.0]
    assert (band[-1] - band[0]) == pytest.approx(15e3, rel=0.01)
    assert (band[-1] + band[0]) / 2 == pytest.approx(45.1e6, abs=50)
    assert g[600] == pytest.approx(-2.0, abs=0.05)
    assert np.interp(45.1e6 + 25e3, f, g) < -35  # four poles


def test_a_three_pin_resistor_is_a_potentiometer_with_its_wiper_on_pin_2():
    from quirket.blocks import Potentiometer, VSource

    c = Circuit("p")
    c.add(VSource("V1", p="top", n="GND", dc=10.0))
    c.add(Potentiometer("R1", a="GND", w="mid", b="top", r=20e3, position=0.25))
    assert c.run(1e-6).v("mid").y[-1] == pytest.approx(2.5, rel=1e-6)  # node gmin


def test_a_bench_sets_its_own_solver_step():
    from quirket.bench import Bench

    b = Bench.from_config("tune", {"run": {"max_step": 20e-6}})
    assert b.run == {"max_step": 20e-6}
    with pytest.raises(ValueError, match="takes"):
        Bench.from_config("tune", {"run": {"speed": 2}})


class _Unpowered(Block):
    def build(self, b):
        b.vsource("vp", "GND", [(0, 5.0), (1e-6, 5.0), (2e-6, 0.05)], name="VP")  # supply falls away
        b.vsource("in", "GND", 1.0, name="VIN")
        b.resistor("o", "GND", 10e3, name="RL")


def test_an_op_amp_whose_supply_falls_below_its_swing_sits_midway():
    from quirket.parts.opamp import OpAmp

    c = Circuit("u")
    c.add(_Unpowered("A"))
    c.add(OpAmp("U1", INP="in", INN="o", OUT="o", VPOS="vp", VNEG="GND", swing_hi=0.1, swing_lo=0.1))
    w = c.run(5e-6, max_step=50e-9).v("o")
    assert np.interp(0.9e-6, w.t, w.y) == pytest.approx(1.0, abs=1e-3)  # a follower, powered
    assert w.y[-1] == pytest.approx(0.025, abs=1e-3)  # unpowered: midway between the rails


def test_a_strong_pull_down_beats_a_weak_internal_pull_up():
    from quirket.core.digital import resolve_weak

    assert resolve_weak(["H", "L"], [100e3, 1e3]) == 0
    assert resolve_weak(["H", "L"], [1e3, 100e3]) == 1
    assert resolve_weak(["H", "L"], [10e3, 10e3]) == "X"
    assert resolve_weak(["H", "L"], [None, 1e3]) == "X"
    assert resolve_weak(["H", "L", 1], [100e3, 1e3, None]) == 1


def test_an_expander_input_pin_with_a_1k_pull_down_reads_low():
    from quirket.blocks import Pull
    from quirket.core.circuit import Circuit
    from quirket.parts.ti import PCA9554A

    c = Circuit("pd")
    u = PCA9554A("U1", P1="EN", VCC="+3V3", GND="GND")
    c.add(u)
    c.add(Pull("R1", y="EN", rail="GND", level="L", r=1e3))
    from quirket.blocks import VSource
    c.add(VSource("V1", p="+3V3", n="GND", dc=3.3))
    c.run(1e-6)
    assert u.P1.value == 0


def test_an_expander_input_pin_on_an_analog_net_leaves_its_pull_down_in_charge():
    from quirket.blocks import Resistor, VSource
    from quirket.core.circuit import Circuit
    from quirket.library import bridge_analog_outputs
    from quirket.parts.ti import PCA9554A

    c = Circuit("pd_analog")
    c.add(PCA9554A("U1", P7="PTT", VCC="+3V3", GND="GND"))
    c.add(Resistor("R1", a="PTT", b="GND", r=1e3))
    c.add(Resistor("R2", a="PTT", b="BASE", r=10e3))  # an analog load: a transistor base
    c.add(Resistor("R3", a="BASE", b="GND", r=10e3))
    c.add(VSource("V1", p="+3V3", n="GND", dc=3.3))
    bridge_analog_outputs(c)
    r = c.run(1e-6)
    assert abs(r.v("PTT").y[-1]) < 0.05
