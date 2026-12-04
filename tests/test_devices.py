"""Transistors at the SPICE model level (quirket.core.devices): bipolar Gummel-Poon and level-1
MOSFET with nonlinear junction and transit-time charge, against ngspice running the same
model cards (vault note "App - outside board trial", fourth trial)."""

import numpy as np
import pytest

from quirket.core.block import Block
from quirket.core.circuit import Circuit
from quirket.core.devices import BJT, Unsupported, depletion
from quirket.io import ngspice

# Fairchild 2N3904 "Process 23" card (2N3904/MMBT3904 data sheet)
Q3904 = {"IS": 6.734e-15, "VAF": 74.03, "BF": 416.4, "NE": 1.259, "ISE": 6.734e-15, "IKF": 66.78e-3, "BR": .7371,
             "NC": 2, "RC": 1, "CJC": 3.638e-12, "MJC": .3085, "VJC": .75, "FC": .5, "CJE": 4.493e-12, "MJE": .2593,
             "VJE": .75, "TR": 239.5e-9, "TF": 301.2e-12, "ITF": .4, "VTF": 4, "XTF": 2, "RB": 10}
# Fairchild 2N3906 card
Q3906 = {"IS": 1.41e-15, "VAF": 18.7, "BF": 180.7, "NE": 1.5, "ISE": 0, "IKF": 80e-3, "BR": 4.977, "NC": 2, "RC": 2.5,
             "CJC": 9.728e-12, "MJC": .5776, "VJC": .75, "FC": .5, "CJE": 8.063e-12, "MJE": .3677, "VJE": .75,
             "TR": 33.42e-9, "TF": 179.3e-12, "ITF": .4, "VTF": 4, "XTF": 6, "RB": 10}
NMOS = {"VTO": 1.2, "KP": 0.5, "LAMBDA": 0.01, "RD": 0.5, "RS": 0.3, "RG": 20, "CGSO": 12e-12, "CGDO": 1.5e-12,
            "CBD": 8e-12, "PB": 0.8, "MJ": 0.4, "IS": 1e-12}

needs_ngspice = pytest.mark.skipif(not ngspice.available(), reason="ngspice not installed")


def _last(w):
    return float(w.y[-1])


class CE(Block):
    """Common-emitter stage, divider bias, emitter bypass, AC-coupled input."""

    def build(self, b):
        b.vsource("vcc", "GND", 12.0, name="VCC")
        b.resistor("vcc", "base", 47e3, name="R1")
        b.resistor("base", "GND", 10e3, name="R2")
        b.resistor("vcc", "col", 2.2e3, name="RC")
        b.resistor("em", "GND", 470, name="RE")
        b.capacitor("em", "GND", 10e-6, name="CE")
        b.capacitor("in", "base", 1e-6, name="CIN")
        b.resistor("in", "GND", 50.0, name="RS")
        b.bjt("col", "base", "em", name="Q1", **Q3904)


def test_depletion_charge_is_the_integral_of_its_capacitance():
    for v0, v1 in ((-5.0, 0.2), (0.0, 0.7), (-1.0, 0.9)):
        vs = np.linspace(v0, v1, 4001)
        cs = np.array([depletion(v, 4e-12, 0.75, 0.33)[1] for v in vs])
        dq = depletion(v1, 4e-12, 0.75, 0.33)[0] - depletion(v0, 4e-12, 0.75, 0.33)[0]
        assert abs(np.trapezoid(cs, vs) - dq) < 1e-6 * abs(dq) + 1e-20


def test_bjt_jacobian_matches_finite_differences():
    q = BJT("Q", "c", "b", "e", "c", "b", "e", 1, **{k.lower(): v for k, v in Q3904.items()})
    for vbe, vbc in ((0.65, -5.0), (0.72, 0.3), (0.3, -0.2)):
        base = q._core(vbe, vbc)
        h = 1e-7
        up_be, up_bc = q._core(vbe + h, vbc), q._core(vbe, vbc + h)
        for i, (dbe, dbc) in ((0, (2, 3)), (1, (4, 5))):  # (ic, ib) and their derivatives
            assert base[dbe] == pytest.approx((up_be[i] - base[i]) / h, rel=1e-3, abs=1e-9)
            assert base[dbc] == pytest.approx((up_bc[i] - base[i]) / h, rel=1e-3, abs=1e-9)
        # charges: qbe wrt vbe and vbc, qbc wrt vbc
        assert base[7] == pytest.approx((up_be[6] - base[6]) / h, rel=1e-3, abs=1e-18)
        assert base[8] == pytest.approx((up_bc[6] - base[6]) / h, rel=1e-3, abs=1e-18)
        assert base[10] == pytest.approx((up_bc[9] - base[9]) / h, rel=1e-3, abs=1e-18)


def test_unmodelled_parameters_are_refused():
    with pytest.raises(Unsupported, match="RBM"):
        BJT("Q", "c", "b", "e", "c", "b", "e", 1, rbm=3.6)
    with pytest.raises(Unsupported, match="CJS"):
        BJT("Q", "c", "b", "e", "c", "b", "e", 1, cjs=1e-12)
    BJT("Q", "c", "b", "e", "c", "b", "e", 1, cjs=0, kf=0, af=1, xti=3, eg=1.11)  # neutral


@needs_ngspice
def test_bjt_bias_matches_ngspice():
    c = Circuit("ce")
    c.add(CE("A"))
    r = c.run(1e-6, reltol=1e-5)
    ref = ngspice.run(c.spice(stop=1e-6, options="reltol=1e-5", save=["base", "col", "em"]))
    for n in ("base", "col", "em"):
        assert _last(r.v(n)) == pytest.approx(_last(ref[n]), abs=1e-3)
    # the stage is biased where the hand estimate puts it (Ic ~ (Vb - 0.65) / 470)
    ic = (12.0 - _last(r.v("col"))) / 2.2e3
    assert 2.0e-3 < ic < 3.2e-3


@needs_ngspice
def test_bjt_small_signal_gain_matches_ngspice_ac():
    c = Circuit("ce")
    c.add(CE("A"))
    net = c.spice().replace(".end", "IAC 0 in DC 0 AC 1\n.ac dec 5 1e3 200e6\n.end")
    fr, d = ngspice.run_ac(net)
    theirs = d["col"] / d["in"]
    res = c.ac(fr, {"in": 1.0})
    ours = res.v("col") / res.v("in")
    # gain (46 dB) through the coupling corner and the transit-time and Miller roll-off: 0.5 %
    assert np.max(np.abs(ours / theirs - 1)) < 0.005
    assert np.abs(ours[0]) > 50 and np.abs(ours[-1]) < np.abs(ours[0]) / 3


class Switcher(Block):
    """A saturating inverter: 0-5 V pulse through 4.7k into the base, 1k to 5 V."""

    def build(self, b):
        b.vsource("vcc", "GND", 5.0, name="VCC")
        b.vsource("vin", "GND", [(0, 0), (100e-9, 0), (105e-9, 5), (600e-9, 5), (605e-9, 0),
                                 (1.5e-6, 0)], name="VIN")
        b.resistor("vin", "base", 4.7e3, name="RB")
        b.resistor("vcc", "col", 1e3, name="RL")
        b.capacitor("col", "GND", 5e-12, name="CL")
        b.bjt("col", "base", "GND", name="Q1", **Q3904)


@needs_ngspice
def test_bjt_switching_with_stored_charge_matches_ngspice():
    from quirket.compare import tube_error

    c = Circuit("sw")
    c.add(Switcher("A"))
    r = c.run(1.5e-6, reltol=1e-5, max_step=2e-9)
    ref = ngspice.run(c.spice(stop=1.5e-6, options="reltol=1e-5", maxstep=1e-9,
                              save=["col", "base"]))
    # saturated, then a storage delay before the collector rises (TR = 240 ns stored charge)
    assert _last(ref["col"]) > 4.9 and float(np.interp(500e-9, ref["col"].t, ref["col"].y)) < 0.3
    assert tube_error(r.v("col"), ref["col"], 2e-9) < 0.01 * 5.0
    assert tube_error(r.v("base"), ref["base"], 2e-9) < 0.01 * 1.0


class PnpFollower(Block):
    def build(self, b):
        b.vsource("vcc", "GND", 10.0, name="VCC")
        b.vsource("vin", "GND", [(0, 3.0), (1e-6, 3.0), (1.01e-6, 6.0), (3e-6, 6.0)], name="VIN")
        b.resistor("vcc", "em", 4.7e3, name="RE")
        b.bjt("GND", "vin", "em", polarity=-1, name="Q1", **Q3906)
        b.capacitor("em", "GND", 20e-12, name="CL")


@needs_ngspice
def test_pnp_matches_ngspice():
    from quirket.compare import tube_error

    c = Circuit("pnp")
    c.add(PnpFollower("A"))
    r = c.run(3e-6, reltol=1e-5, max_step=5e-9)
    ref = ngspice.run(c.spice(stop=3e-6, options="reltol=1e-5", maxstep=2e-9, save=["em"]))
    assert _last(ref["em"]) == pytest.approx(6.0 + 0.6, abs=0.1)  # a VBE above the base
    assert tube_error(r.v("em"), ref["em"], 5e-9) < 2e-3


class LevelShift(Block):
    """The I2C bidirectional level shifter: an N-MOSFET, gate on the low rail, pull-ups on both
    sides; the low side driven by an open-drain stand-in (a switch to ground)."""

    def build(self, b):
        b.vsource("v33", "GND", 3.3, name="V33")
        b.vsource("v5", "GND", 5.0, name="V5")
        b.vsource("drv", "GND", [(0, 3.3), (0.5e-6, 3.3), (0.51e-6, 0.0), (3e-6, 0.0),
                                 (3.01e-6, 3.3), (6e-6, 3.3)], name="VDRV")
        b.resistor("drv", "lo", 200.0, name="RDRV")
        b.resistor("v33", "lo", 10e3, name="RPL")
        b.resistor("v5", "hi", 10e3, name="RPH")
        b.capacitor("hi", "GND", 50e-12, name="CBUS")
        b.mosfet("hi", "v33", "lo", name="M1", **NMOS)


@needs_ngspice
def test_mosfet_level_shifter_matches_ngspice():
    from quirket.compare import tube_error

    c = Circuit("ls")
    c.add(LevelShift("A"))
    r = c.run(6e-6, reltol=1e-5, max_step=10e-9)
    ref = ngspice.run(c.spice(stop=6e-6, options="reltol=1e-5", maxstep=5e-9, save=["hi", "lo"]))
    hi = ref["hi"]
    assert _last(hi) == pytest.approx(5.0, abs=0.05)
    assert float(np.interp(2.5e-6, hi.t, hi.y)) < 0.5  # pulled low through the channel
    assert tube_error(r.v("hi"), hi, 10e-9) < 0.01 * 5.0
    assert tube_error(r.v("lo"), ref["lo"], 10e-9) < 0.01 * 3.3


class Pmos(Block):
    def build(self, b):
        b.vsource("vdd", "GND", 12.0, name="VDD")
        b.vsource("vg", "GND", [(0, 12.0), (1e-6, 12.0), (1.1e-6, 0.0), (4e-6, 0.0)], name="VG")
        b.resistor("vg", "g", 100.0, name="RGATE")
        b.resistor("out", "GND", 50.0, name="RL")
        b.capacitor("out", "GND", 1e-9, name="CL")
        b.mosfet("out", "g", "vdd", polarity=-1, name="M1",
                 **dict(NMOS, VTO=-1.5, KP=3.0))


@needs_ngspice
def test_pmos_high_side_switch_matches_ngspice():
    from quirket.compare import tube_error

    c = Circuit("pm")
    c.add(Pmos("A"))
    r = c.run(4e-6, reltol=1e-5, max_step=10e-9)
    ref = ngspice.run(c.spice(stop=4e-6, options="reltol=1e-5", maxstep=5e-9, save=["out"]))
    assert _last(ref["out"]) > 11.5 and float(np.interp(0.9e-6, ref["out"].t, ref["out"].y)) < 0.01
    assert tube_error(r.v("out"), ref["out"], 10e-9) < 0.01 * 12.0
