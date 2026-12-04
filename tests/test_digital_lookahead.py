"""Digital lookahead (Engine.run): digital events that change nothing analog do not stop the
analog step. Every bench here runs twice, with the lookahead and with every event time as a
breakpoint (the earlier engine), and the two must agree; the lookahead must take far fewer
analog steps when the logic is much faster than the analog side.
Decision: vault/Milestones/M0-setup/Decisions/Core - solver.md (digital lookahead)."""

import numpy as np
import pytest

from quirket.blocks import Capacitor, Resistor, VSource
from quirket.core.block import Analog, Block, Digital
from quirket.core.circuit import Circuit


class Clock(Block):
    CLK = Digital(out=True)

    def __init__(self, name, period=10e-9, **kw):
        super().__init__(name, **kw)
        self.period = period

    async def process(self):
        lv = 0
        while True:
            self.CLK.set(lv)
            lv ^= 1
            await self.delay(self.period / 2)


class Divider(Block):
    """Pure logic: Q toggles every ``n`` rising clock edges (a counter's top bit)."""

    CLK = Digital()
    Q = Digital(out=True)

    def __init__(self, name, n=32, **kw):
        super().__init__(name, **kw)
        self.n, self.k, self.q = n, 0, 0

    @Block.on(CLK)
    def _clk(self, level, t):
        if level == 1:
            self.k += 1
            if self.k == self.n:
                self.k, self.q = 0, self.q ^ 1
                self.Q.set(self.q, after=1e-9)


class Buffer(Block):
    """Logic in, analog push-pull out (a CMOS output driver)."""

    A = Digital()
    Y = Analog()
    VCC = Analog()
    GND = Analog()

    def build(self, b):
        self.drv = b.driver(self.Y, self.VCC, self.GND, r_up=50.0, t_rise=1e-9)

    @Block.on(A)
    def _a(self, level, t):
        self.drv.set(level)


class Sampler(Block):
    """Reads an analog voltage on every rising clock edge (an ADC's sampling instant)."""

    CLK = Digital()
    A = Analog()

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        self.samples = []

    @Block.on(CLK)
    def _clk(self, level, t):
        if level == 1:
            self.samples.append((t, self.voltage(self.A)))


class Comparator(Block):
    """Analog in, logic out through a watch with hysteresis."""

    IN = Analog()
    Y = Digital(out=True)

    def build(self, b):
        b.watch(self.IN, 1.0, 0.9, lambda lv, t: self.Y.set(lv, after=0.5e-9))


class Inverter(Block):
    A = Digital()
    Y = Digital(out=True)

    @Block.on(A)
    def _a(self, level, t):
        self.Y.set(1 - level if level in (0, 1) else "X", after=2e-9)


def _divider_bench(sample=False):
    c = Circuit("lookahead")
    c.add(VSource("V1", p="vcc", n="GND", dc=3.3))
    c.add(Clock("CK", CLK="clk", period=4e-9))
    c.add(Divider("DIV", CLK="clk", Q="q", n=50))
    c.add(Buffer("BUF", A="q", Y="drv", VCC="vcc", GND="GND"))
    c.add(Resistor("R1", a="drv", b="rc", value=1e3))
    c.add(Capacitor("C1", a="rc", b="GND", value=20e-12))
    if sample:
        c.add(Sampler("S", CLK="clk", A="rc"))
    return c


def _run(make, stop, lookahead, **kw):
    c = make()
    res = c.run(stop, digital_lookahead=lookahead, **kw)
    return c, res


def test_logic_only_events_do_not_cut_analog_steps():
    stop = 2e-6
    _, on = _run(_divider_bench, stop, True)
    _, off = _run(_divider_bench, stop, False)
    # 1000 clock edges; Q toggles 10 times
    assert on.engine.stats["digital_events"] > 1000
    assert on.engine.stats["steps"] < off.engine.stats["steps"] / 3
    t = np.linspace(0, stop, 4001)
    v_on, v_off = on.v("rc"), off.v("rc")
    err = np.max(np.abs(np.interp(t, v_on.t, v_on.y) - np.interp(t, v_off.t, v_off.y)))
    assert err < 0.01 * 3.3, err
    assert [lv for _, lv in on.d("q").events] == [lv for _, lv in off.d("q").events]


def test_driver_edges_land_on_their_command_times():
    stop = 1e-6
    _, on = _run(_divider_bench, stop, True)
    _, off = _run(_divider_bench, stop, False)
    t_on = on.v("drv").crossings(1.65)
    t_off = off.v("drv").crossings(1.65)
    assert len(t_on) == len(t_off) == 5
    assert np.max(np.abs(np.asarray(t_on) - np.asarray(t_off))) < 10e-12


def test_a_voltage_read_between_steps_is_solved_at_its_instant():
    stop = 1e-6
    c_on, on = _run(lambda: _divider_bench(sample=True), stop, True)
    c_off, _ = _run(lambda: _divider_bench(sample=True), stop, False)
    s_on = np.array(c_on.blocks["S"].samples)
    s_off = np.array(c_off.blocks["S"].samples)
    assert s_on.shape == s_off.shape
    assert np.allclose(s_on[:, 0], s_off[:, 0])
    assert np.max(np.abs(s_on[:, 1] - s_off[:, 1])) < 0.01 * 3.3
    assert on.engine.stats["probe_solves"] > 0


def _watch_bench():
    from quirket.blocks.passive import VPulse

    c = Circuit("watch")
    c.add(VSource("V1", p="vcc", n="GND", dc=3.3))
    c.add(VPulse("VP", p="src", n="GND", v1=0.0, v2=2.0, td=10e-9, tr=1e-9, tf=1e-9,
                 pw=200e-9, per=400e-9, n_pulses=2))
    c.add(Resistor("R1", a="src", b="ramp", value=1e3))
    c.add(Capacitor("C1", a="ramp", b="GND", value=50e-12))
    c.add(Comparator("CMP", IN="ramp", Y="d1"))
    c.add(Inverter("I1", A="d1", Y="d2"))
    c.add(Inverter("I2", A="d2", Y="d3"))
    c.add(Buffer("BUF", A="d3", Y="out", VCC="vcc", GND="GND"))
    c.add(Resistor("R2", a="out", b="GND", value=10e3))
    c.add(Clock("CK", CLK="clk", period=1e-9))  # busy unrelated logic
    return c


def test_watch_crossings_and_logic_chains_keep_their_order_and_times():
    # Without the busy clock forcing tiny steps, the crossing is as accurate as the analog
    # tolerance: run tight so both engines sit well inside the 30 ps the test allows.
    stop = 800e-9
    _, on = _run(_watch_bench, stop, True, reltol=1e-5)
    _, off = _run(_watch_bench, stop, False, reltol=1e-5)
    d_on, d_off = on.d("d3").events, off.d("d3").events
    assert [lv for _, lv in d_on] == [lv for _, lv in d_off]
    assert np.allclose([t for t, _ in d_on], [t for t, _ in d_off], atol=30e-12)
    # reference: RC charged by a 1 ns ramp to 2 V from 10 ns crosses 1.0 V at 45.158 ns
    # (scipy solve_ivp, rtol 1e-10), then 0.5 + 2 + 2 ns of logic delay
    assert abs(d_on[1][0] - 49.658e-9) < 30e-12
    x_on = on.v("out").crossings(1.65)
    x_off = off.v("out").crossings(1.65)
    assert len(x_on) == len(x_off) == 4
    assert np.max(np.abs(np.asarray(x_on) - np.asarray(x_off))) < 30e-12
    assert on.engine.stats["steps"] < off.engine.stats["steps"] / 10


@pytest.mark.parametrize("method", ["trap", "gear2"])
def test_both_integration_methods(method):
    stop = 5e-7
    _, on = _run(_divider_bench, stop, True, method=method)
    _, off = _run(_divider_bench, stop, False, method=method)
    t = np.linspace(0, stop, 2001)
    err = np.max(np.abs(np.interp(t, on.v("rc").t, on.v("rc").y)
                        - np.interp(t, off.v("rc").t, off.v("rc").y)))
    assert err < 0.01 * 3.3
