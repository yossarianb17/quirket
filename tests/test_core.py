import math

import numpy as np
import pytest

from quirket import Analog, Block, Circuit, Digital, Param, Waveform
from quirket.blocks import Capacitor, Inductor, Resistor, VPulse, VSource
from quirket.core.digital import resolve
from quirket.digital import Pattern, bit_errors, prbs_bytes, uart_frame


def test_rc_step_matches_analytic():
    c = Circuit("rc")
    c.add(VPulse("V1", "in", "GND", v1=0, v2=1, td=1e-6, tr=1e-12, tf=1e-12, pw=1, per=2))
    c.add(Resistor("R1", "in", "out", 1e3))
    c.add(Capacitor("C1", "out", "GND", 1e-9))
    r = c.run(6e-6, reltol=1e-5)
    for t in (1.5e-6, 2e-6, 4e-6):
        exact = 1 - math.exp(-(t - 1e-6) / 1e-6)
        assert abs(r.v("out").at(t) - exact) < 2e-4


def test_lc_tank_frequency():
    # 1 uH, 1 nF: f = 5.033 MHz; trapezoid keeps the oscillation undamped
    c = Circuit("lc")
    c.add(VPulse("V1", "in", "GND", v1=0, v2=1, td=0, tr=1e-12, tf=1e-12, pw=1, per=2))
    c.add(Resistor("R1", "in", "a", 1e-3))
    c.add(Inductor("L1", "a", "out", 1e-6))
    c.add(Capacitor("C1", "out", "GND", 1e-9))
    r = c.run(2e-6, reltol=1e-5, max_step=5e-9)
    cr = r.v("out").crossings(1.0, +1)
    f = 1 / np.mean(np.diff(cr))
    assert f == pytest.approx(1 / (2 * math.pi * math.sqrt(1e-15)), rel=2e-3)


def test_resolve_levels():
    assert resolve([1, "Z"]) == 1
    assert resolve([1, 0]) == "X"
    assert resolve(["H", "Z"]) == 1
    assert resolve([0, "H"]) == 0
    assert resolve(["Z"]) == "Z"


class Inverter(Block):
    A = Digital()
    Y = Digital(out=True)
    t_pd = Param(3e-9, "s", "delay")

    @Block.on(A)
    def changed(self, level, t):
        self.Y.set(1 - level if level in (0, 1) else "X", after=self.t_pd)


def test_digital_callback_and_process():
    c = Circuit("inv")
    c.add(Pattern("P", OUT="a", init=0, times=(10e-9, 30e-9), levels=(1, 0)))
    c.add(Inverter("U1", A="a", Y="y"))
    c.add(VSource("V1", p="VCC", n="GND", dc=1.0))  # analog part so the engine has a node
    r = c.run(50e-9)
    assert r.d("y").events == [(pytest.approx(3e-9), 1), (pytest.approx(13e-9), 0),
                               (pytest.approx(33e-9), 1)]


def test_digital_on_analog_net_is_an_error():
    class Probe(Block):
        A = Analog()

    c = Circuit("bad")
    c.add(Pattern("P", OUT="n1"))
    c.add(Probe("X", A="n1"))
    c.add(Resistor("R1", "n1", "GND", 1.0))
    with pytest.raises(ValueError, match="bridge"):
        c.run(1e-9)


def test_unknown_kwarg_rejected():
    with pytest.raises(TypeError):
        Resistor("R1", "a", "b", 1.0, bogus=3)


def test_uart_helpers():
    assert uart_frame(0x41) == [0, 1, 0, 0, 0, 0, 0, 1, 0, 1]
    assert len(prbs_bytes(16)) == 16 and prbs_bytes(16) == prbs_bytes(16)
    assert bit_errors(b"\x00\xff", b"\x01\xff") == (1, 16)
    assert bit_errors(b"\x00\xff", b"\x00") == (8, 16)


def test_waveform_arithmetic_and_crossings():
    a = Waveform([0, 1, 2], [0, 2, 0])
    b = Waveform([0, 2], [1, 1])
    d = a - b
    assert d.at(1.0) == pytest.approx(1.0)
    assert list(d.crossings(0.0)) == pytest.approx([0.5, 1.5])
