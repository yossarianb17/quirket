"""Small-signal noise analysis (quirket.core.noise) against closed-form results: resistor
thermal noise, kT/C, diode shot noise, BJT and MOSFET amplifier output noise, input-referred
noise. Decision: vault/Milestones/M8-mixed-signal/Decisions/Engine - noise.md."""

import math

import numpy as np
import pytest

from quirket import Analog, Block, Circuit
from quirket.blocks import Capacitor, ISource, Resistor, VSource
from quirket.core.noise import K_B, Q_E, T_NOM

KT4 = 4 * K_B * T_NOM


def test_resistor_divider_thermal_noise():
    c = Circuit("div")
    c.add(VSource("V1", p="vin", n="GND", dc=1.0))
    c.add(Resistor("R1", a="vin", b="out", value=1e3))
    c.add(Resistor("R2", a="out", b="GND", value=3e3))
    nr = c.noise([1e3], "out")
    assert nr.density()[0] == pytest.approx(math.sqrt(KT4 * 750.0), rel=1e-6)
    share = dict(nr.top())
    assert share["R1"] == pytest.approx(0.75, rel=1e-6)


def test_rc_integrates_to_kt_over_c():
    c = Circuit("rc")
    c.add(Resistor("R1", a="out", b="GND", value=1e3))
    c.add(Capacitor("C1", a="out", b="GND", value=1e-9))
    f = np.logspace(0, 12, 4000)
    nr = c.noise(f, "out")
    assert nr.integrated() == pytest.approx(math.sqrt(K_B * T_NOM / 1e-9), rel=0.01)
    assert nr.density()[0] == pytest.approx(math.sqrt(KT4 * 1e3), rel=1e-4)


class D1(Block):
    a = Analog()
    k = Analog()

    def build(self, b):
        b.diode(self.a, self.k, i_s=1e-14, n=1.0)


def test_diode_shot_noise():
    i = 1e-3
    c = Circuit("d")
    c.add(ISource("I1", p="GND", n="a", dc=i))  # pushes i into node a
    c.add(D1("D", a="a", k="GND"))
    nr = c.noise([1e3], "a")
    rd = 0.025852 / i
    assert nr.density()[0] == pytest.approx(math.sqrt(2 * Q_E * i) * rd, rel=0.01)


class CE(Block):
    """Common-emitter stage, base held by a source (rb = 0, no Early effect)."""

    b_ = Analog()
    c = Analog()
    e = Analog()

    def build(self, b):
        b.bjt(self.c, self.b_, self.e, IS=1e-15, BF=100)


def test_bjt_collector_shot_noise_on_its_load():
    rc = 1e3
    c = Circuit("ce")
    c.add(VSource("VCC", p="vcc", n="GND", dc=10.0))
    c.add(VSource("VB", p="b", n="GND", dc=0.70))
    c.add(Resistor("RC", a="vcc", b="c", value=rc))
    c.add(CE("Q1", b_="b", c="c", e="GND"))
    nr = c.noise([1e3], "c", input="VB")
    ac = c.ac([1e3], {})  # operating point
    ic = (10.0 - ac.op("c")) / rc
    want = KT4 * rc + 2 * Q_E * ic * rc**2
    assert nr.total[0] == pytest.approx(want, rel=0.01)
    gm = ic / (1.380649e-23 * 300.15 / Q_E)
    assert nr.gain[0] == pytest.approx(gm * rc, rel=0.01)
    assert nr.input_density()[0] == pytest.approx(math.sqrt(want) / (gm * rc), rel=0.02)


class CS(Block):
    d = Analog()
    g = Analog()
    s = Analog()

    def build(self, b):
        b.mosfet(self.d, self.g, self.s, VTO=1.0, KP=2e-3, LAMBDA=0.0)


def test_mosfet_channel_noise_on_its_load():
    rd = 2e3
    c = Circuit("cs")
    c.add(VSource("VDD", p="vdd", n="GND", dc=5.0))
    c.add(VSource("VG", p="g", n="GND", dc=2.0))
    c.add(Resistor("RD", a="vdd", b="d", value=rd))
    c.add(CS("M1", d="d", g="g", s="GND"))
    nr = c.noise([1e3], "d")
    gm = 2e-3 * (2.0 - 1.0)  # saturation: kp (vgs - vto)
    want = KT4 * rd + KT4 * 2 / 3 * gm * rd**2
    assert nr.total[0] == pytest.approx(want, rel=0.01)
