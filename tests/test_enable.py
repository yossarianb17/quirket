"""AM26C31 enables (SLLS103P table 7-1, section 5.7) and the rev C DE line."""

import pytest

from quirket.blocks import Resistor, Tie, VSource
from quirket.core.circuit import Circuit
from quirket.digital import Pattern
from quirket.parts.ti import AM26C31


def enable_bench(g_edges=None, gn_level=1, a_level=0):
    """One driver into 100 ohm with a 1 k idle bias (Y up, Z down), as a far receiver has.
    ``g_edges``: [(t, level), ...] for G from level 0 at t = 0; None leaves G floating."""
    c = Circuit("enable")
    c.add(VSource("V1", p="VCC", n="GND", dc=5.0))
    c.add(Pattern("SA", OUT="A", init=a_level))
    if g_edges is not None:
        c.add(Pattern("SG", OUT="G", init=0, times=tuple(t for t, _ in g_edges),
                      levels=tuple(lv for _, lv in g_edges)))
    c.add(Tie("TGN", y="GN", rail="VCC" if gn_level else "GND", level=gn_level))
    c.add(AM26C31("U1", A="A", Y="Y", Z="Z", VCC="VCC", GND="GND", G="G", G_N="GN"))
    c.add(Resistor("RL", "Y", "Z", 100.0))
    c.add(Resistor("RB1", "VCC", "Y", 1e3))
    c.add(Resistor("RB2", "Z", "GND", 1e3))
    return c


V_IDLE = 5.0 * 100 / 2100  # bias divider across the load with the driver off


def test_enable_truth_table_and_high_impedance():
    r = enable_bench([(1e-6, 1), (2e-6, 0)]).run(3e-6)
    vod = r.v("Y") - r.v("Z")
    assert vod.at(0.5e-6) == pytest.approx(V_IDLE, abs=1e-3)  # G low, G# high: Z
    assert vod.at(1.5e-6) < -2.5  # G high: driving A = 0
    assert vod.at(2.5e-6) == pytest.approx(V_IDLE, abs=1e-3)  # off again
    # G# low enables whatever G does
    r2 = enable_bench([], gn_level=0).run(1e-6)
    assert (r2.v("Y") - r2.v("Z")).at(0.5e-6) < -2.5


def test_enable_and_disable_times_match_datasheet():
    """tPZH/tPZL 10 ns and tPHZ/tPLZ 7 ns typ; the output ramp adds about half t_ramp."""
    r = enable_bench([(1e-6, 1), (2e-6, 0)]).run(3e-6)
    vod = r.v("Y") - r.v("Z")
    mid = (V_IDLE + vod.at(1.5e-6)) / 2
    t_on = vod.crossings(mid, direction=-1)
    t_off = vod.crossings(mid, direction=+1)
    assert 10e-9 <= t_on[0] - 1e-6 <= 19e-9  # datasheet typ 10, max 19 ns
    assert 7e-9 <= t_off[-1] - 2e-6 <= 16e-9  # datasheet typ 7, max 16 ns


def test_floating_enable_leaves_outputs_off():
    c = enable_bench(None)  # G never driven: floating CMOS input
    r = c.run(1e-6)
    assert (r.v("Y") - r.v("Z")).at(0.5e-6) == pytest.approx(V_IDLE, abs=1e-3)
