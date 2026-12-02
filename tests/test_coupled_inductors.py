"""CoupledInductors: an inductance matrix element (M5 stage D)."""

import math

import numpy as np
import pytest

from quirket.core import elements as E
from quirket.core.block import Block
from quirket.core.circuit import Circuit


class Pair(Block):
    def build(self, b):
        b.vsource("in", "GND", [(0.0, 0.0), (1e-12, 1.0)], name="V1")
        b.resistor("in", "p", 10.0, name="R1")
        b.coupled_inductors([("p", "GND"), ("s", "GND")], [[1e-6, 0.4e-6], [0.4e-6, 2e-6]],
                            name="K")
        b.resistor("s", "GND", 1e9, name="R2")


def test_open_secondary_sees_m_di_dt():
    c = Circuit("k")
    c.add(Pair("x"))
    r = c.run(0.5e-6, reltol=1e-6, record="all")
    tau = 1e-6 / 10.0
    t = r.v("s").t
    m = t > 5e-9
    want = 0.4 * np.exp(-t[m] / tau)  # M / L1 * V * exp(-t R / L1)
    assert np.max(np.abs(r.v("s").y[m] - want)) < 2e-3
    assert r.v("p").y[-1] == pytest.approx(math.exp(-0.5e-6 / tau), abs=2e-3)


def test_checks_and_spice():
    with pytest.raises(ValueError, match="positive definite"):
        E.CoupledInductors("k", [("a", "b"), ("c", "d")], [[1e-6, 2e-6], [2e-6, 1e-6]])
    with pytest.raises(ValueError, match="symmetric"):
        E.CoupledInductors("k", [("a", "b"), ("c", "d")], [[1e-6, 0.1e-6], [0.2e-6, 1e-6]])
    k = E.CoupledInductors("k", [("a", "b"), ("c", "GND")], [[1e-6, 0.5e-6], [0.5e-6, 4e-6]])
    lines = k.spice(lambda n: "0" if n == "GND" else n)
    assert lines[0] == "Lk_0 a b 1e-06"
    assert lines[1] == "Lk_1 c 0 4e-06"
    assert lines[2] == "Kk_0_1 Lk_0 Lk_1 0.25"


def test_matches_ngspice():
    from quirket.compare import tube_error
    from quirket.io import ngspice

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    c = Circuit("k")
    c.add(Pair("x"))
    r = c.run(0.5e-6, reltol=1e-6, record="all")
    ref = ngspice.run(c.spice(stop=0.5e-6, options="reltol=1e-6", maxstep=1e-9,
                              save=["p", "s"]))
    for n in ("p", "s"):
        assert tube_error(r.v(n), ref[n], 1e-9) < 2e-3
