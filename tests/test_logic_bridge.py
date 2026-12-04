"""Logic outputs driving analog loads (quirket.library.bridge_analog_outputs, LogicOutput):
push-pull outputs into a transistor base, and an I2C bus through a MOSFET level shifter with
open-drain pins on both sides (vault note "App - outside board trial", fourth trial)."""

import numpy as np

from quirket.blocks import Resistor, VSource
from quirket.core.block import Analog, Block, Digital
from quirket.core.circuit import Circuit
from quirket.digital.i2c import I2CController, I2CTarget
from quirket.library import bridge_analog_inputs, bridge_analog_outputs, bridge_pull_resistors

NMOS = {"VTO": 1.25, "KP": 0.3, "LAMBDA": 0.01, "CGSO": 10e-12, "CGDO": 1.4e-12, "CBD": 3e-12, "IS": 1e-12}


class Master(Block):
    SCL = Digital(open_drain=True)
    SDA = Digital(open_drain=True)
    VCC = Analog()
    GND = Analog()
    out_rail = "VCC"

    async def process(self):
        self.bus = I2CController(self, self.SCL, self.SDA, rate=100e3)
        await self.delay(5e-6)
        self.done = await self.bus.write(0x62, bytes([0x0A, 0xBC]))
        self.miss = await self.bus.write(0x63, bytes([0x00]))


class Target(Block):
    SCL = Digital()
    SDA = Digital(open_drain=True)
    VCC = Analog()
    GND = Analog()
    out_rail = "VCC"

    async def process(self):
        self.got = []
        self.dev = I2CTarget(self, self.SCL, self.SDA, 0x62,
                             on_write=lambda byte, i, t: self.got.append(byte) or True)
        self.dev.start()


class Shifter(Block):
    lo = Analog()
    hi = Analog()
    gate = Analog()

    def build(self, b):
        b.mosfet(self.hi, self.gate, self.lo, **NMOS)


def _bus():
    c = Circuit("i2c")
    c.add(VSource("V33", p="v33", n="GND", dc=3.3))
    c.add(VSource("V5", p="v5", n="GND", dc=5.0))
    c.add(Master("M", SCL="scl3", SDA="sda3", VCC="v33", GND="GND"))
    c.add(Target("T", SCL="scl5", SDA="sda5", VCC="v5", GND="GND"))
    for k, (net, rail) in enumerate((("scl3", "v33"), ("sda3", "v33"), ("scl5", "v5"),
                                     ("sda5", "v5"))):
        c.add(Resistor(f"R{k}", a=rail, b=net, r=10e3))
    c.add(Shifter("Q1", lo="scl3", hi="scl5", gate="v33"))
    c.add(Shifter("Q2", lo="sda3", hi="sda5", gate="v33"))
    rails = ("GND", "v33", "v5")
    moved = bridge_analog_outputs(c, rails)
    bridge_analog_inputs(c)
    bridge_pull_resistors(c, rails)
    return c, moved


def test_i2c_through_a_mosfet_level_shifter():
    c, moved = _bus()
    assert sorted(moved) == ["M.SCL", "M.SDA", "T.SDA"]
    r = c.run(700e-6, max_step=0.2e-6)
    m, t = c.blocks["M"], c.blocks["T"]
    assert m.done.ok and list(t.got) == [0x0A, 0xBC]
    assert not m.miss.ok  # nobody at 0x63: NACK
    # the 5 V side swings rail to rail through the shifter
    v = r.v("sda5").y
    assert v.max() > 4.9 and v.min() < 0.4
    # the 3.3 V side is pulled to 3.3 V, not to 5 V
    assert r.v("sda3").y.max() < 3.4


class Gate(Block):
    """A push-pull output: low, then high at 10 us."""

    Y = Digital(out=True)
    VCC = Analog()
    GND = Analog()
    out_rail = "VCC"
    r_oh = 50.0

    async def process(self):
        self.Y.set(0)
        await self.delay(10e-6)
        self.Y.set(1)


class Switch(Block):
    base = Analog()
    col = Analog()

    def build(self, b):
        b.bjt(self.col, self.base, "GND", IS=6.734e-15, BF=416.4, VAF=74.03, RB=10, RC=1,
              CJE=4.493e-12, CJC=3.638e-12, TF=301.2e-12, TR=239.5e-9)


def test_push_pull_output_drives_a_transistor_base():
    c = Circuit("pp")
    c.add(VSource("V33", p="v33", n="GND", dc=3.3))
    c.add(VSource("V12", p="v12", n="GND", dc=12.0))
    c.add(Gate("U1", Y="ctl", VCC="v33", GND="GND"))
    c.add(Resistor("RB", a="ctl", b="base", r=10e3))
    c.add(Resistor("RL", a="v12", b="col", r=10e3))
    c.add(Switch("Q1", base="base", col="col"))
    assert bridge_analog_outputs(c, ("GND", "v33", "v12")) == ["U1.Y"]
    r = c.run(20e-6, max_step=0.1e-6)
    col, ctl = r.v("col"), r.v("ctl")
    assert float(np.interp(9e-6, col.t, col.y)) > 11.9  # off
    assert float(np.interp(19e-6, col.t, col.y)) < 0.3  # saturated
    # the output sags by r_oh x base current: 50 ohm x (3.3 - 0.7) / 10k = 13 mV
    assert 3.27 < float(np.interp(19e-6, ctl.t, ctl.y)) < 3.295
