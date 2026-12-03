"""General parts added for the mixed-signal outside-board trial: a linear regulator element
(AP1117), an I2C bus, the Si5351A clock generator and the ATmega328P (see vault note
"App - outside board trial")."""

import numpy as np
import pytest

from quirket.core.block import Block
from quirket.core.circuit import Circuit
from quirket.parts.diodes import AP1117


class Ramp(Block):
    """VIN ramps 0 -> 6 V; 33 ohm load on VOUT."""

    def build(self, b):
        b.vsource("vin", "GND", [(0.0, 0.0), (1e-3, 6.0)], name="VIN")
        b.resistor("vout", "GND", 33.0, name="RL")


def _ldo_circuit():
    c = Circuit("ldo")
    c.add(Ramp("src"))
    c.add(AP1117("U1", VIN="vin", VOUT="vout", GND="GND"))
    return c


def test_regulator_regions():
    r = _ldo_circuit().run(1e-3, record="all")
    v = r.v("vout")
    vin = r.v("vin")
    # dropout: VOUT follows VIN - 1.2 V less r_out * I
    i = np.argmin(np.abs(vin.t - 0.5e-3))  # VIN 3 V
    want = (vin.y[i] - 1.2) * 33.0 / (33.0 + 0.026)
    assert v.y[i] == pytest.approx(want, rel=1e-3)
    # regulating: 3.3 V less 26 mohm * 100 mA
    assert v.y[-1] == pytest.approx(3.3 * 33.0 / 33.026, rel=1e-4)
    # input current: load current + 5 mA ground current
    i_in = -r.i("VIN") if hasattr(r, "i") else None
    if i_in is not None:
        assert i_in.y[-1] == pytest.approx(v.y[-1] / 33.0 + 5e-3, rel=1e-3)


def test_regulator_matches_ngspice():
    from quirket.compare import tube_error
    from quirket.io import ngspice

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    c = _ldo_circuit()
    r = c.run(1e-3, record="all", reltol=1e-6)
    ref = ngspice.run(c.spice(stop=1e-3, options="reltol=1e-6", maxstep=1e-6, save=["vout"]))
    assert tube_error(r.v("vout"), ref["vout"], 1e-6) < 1e-4
    ivin = ref.get("vvin#branch") or ref.get("vin#branch")
    if ivin is not None:
        # input current = load + ground current (ngspice: current into the source's + node)
        assert -ivin.y[-1] == pytest.approx(ref["vout"].y[-1] / 33.0 + 5e-3, rel=1e-4)


# I2C -------------------------------------------------------------------------------------------
from quirket.blocks import Pull
from quirket.core.block import Digital, Param
from quirket.digital.i2c import I2CController, I2CError, I2CTarget


class Ctl(Block):
    SCL = Digital(out=True)
    SDA = Digital(out=True)
    script = Param(None, "", "async callable(i2c)")
    rate = Param(100e3)

    async def process(self):
        self.i2c = I2CController(self, self.SCL, self.SDA, self.rate)
        self.result = await self.script(self.i2c)


class Regs(Block):
    """A register-file target: first written byte is the pointer, auto-increment."""

    SCL = Digital()
    SDA = Digital()
    address = Param(0x60)

    async def process(self):
        self.regs = bytearray(256)
        self.ptr = 0
        self.stops = []

        def on_write(byte, index, t):
            if index == 0:
                self.ptr = byte
            else:
                self.regs[self.ptr] = byte
                self.ptr = (self.ptr + 1) & 0xFF
            return True

        def on_read(index, t):
            v = self.regs[self.ptr]
            self.ptr = (self.ptr + 1) & 0xFF
            return v

        self.bus = I2CTarget(self, self.SCL, self.SDA, self.address, on_write, on_read,
                             lambda t: self.stops.append(t))
        self.bus.start()


def _bus(script, pulls=True, address=0x60, rate=100e3):
    c = Circuit("i2c")
    c.add(Ctl("m", SCL="scl", SDA="sda", script=script, rate=rate))
    c.add(Regs("s", SCL="scl", SDA="sda", address=address))
    if pulls:
        c.add(Pull("RSCL", y="scl", rail="vcc"))
        c.add(Pull("RSDA", y="sda", rail="vcc"))
    return c


def test_i2c_write_then_read_back():
    async def script(i2c):
        w = await i2c.write(0x60, bytes([0x10, 0xA5, 0x3C, 0x00, 0xFF]))
        r = await i2c.write_read(0x60, bytes([0x10]), 4)
        n = await i2c.write(0x21, bytes([1]))  # nobody there
        return w, r, n

    c = _bus(script)
    res = c.run(2e-3)
    m, s = res.block("m"), res.block("s")
    w, r, n = m.result
    assert w.ok and all(w.acked) and len(w.acked) == 6
    assert bytes(s.regs[0x10:0x14]) == bytes([0xA5, 0x3C, 0x00, 0xFF])
    assert bytes(r.data) == bytes([0xA5, 0x3C, 0x00, 0xFF]) and r.ok
    assert n.acked == [False] and not n.ok
    assert len(s.stops) == 2  # the write, and the write+read (repeated START, one STOP)
    # 100 kHz: address + 5 bytes = 54 clocks, plus START / STOP
    assert w.t_end - w.t_start == pytest.approx(54e-5, rel=0.05)
    # the target's own log agrees
    assert bytes(s.bus.log[0].data) == bytes([0x10, 0xA5, 0x3C, 0x00, 0xFF])
    assert s.bus.log[2].read and bytes(s.bus.log[2].data) == bytes([0xA5, 0x3C, 0x00, 0xFF])


def test_i2c_needs_pull_ups():
    async def script(i2c):
        await i2c.write(0x60, b"\x00")

    with pytest.raises(I2CError, match="pull-up"):
        _bus(script, pulls=False).run(1e-3)


def test_i2c_scl_waveform_rate():
    async def script(i2c):
        await i2c.write(0x60, bytes([0, 1, 2, 3]))

    res = _bus(script, rate=400e3).run(1e-3)
    ev = [t for t, lv in res.d("scl").events if lv == 1]
    periods = np.diff(ev[1:-1])
    assert np.median(periods) == pytest.approx(2.5e-6, rel=1e-6)


# Si5351A ----------------------------------------------------------------------------------------
from quirket.parts import skyworks as sk
from quirket.rf.blocks import RFLoad


def _plan(f_out, f_vco=875e6, f_xtal=25e6, c=1048575):
    """Registers for CLK0 = f_out from PLLA (integer feedback), as an AN619 worked example."""
    fb = f_vco / f_xtal
    ratio = f_vco / f_out
    a = int(ratio)
    b = round((ratio - a) * c)
    regs = {}
    for k, v in enumerate(sk.p_regs(*sk.abc_to_p(int(fb), 0, 1))):
        regs[26 + k] = v
    for k, v in enumerate(sk.p_regs(*sk.abc_to_p(a, b, c))):
        regs[42 + k] = v
    regs[16] = 0x0F  # powered up, PLLA, MultiSynth source, 8 mA
    regs[3] = 0xFE  # CLK0 enabled only
    return regs, f_vco / (a + b / c)


def test_si5351_p_round_trip():
    for a, b, c in [(36, 0, 1), (124, 299_861, 1_048_575), (15, 1, 1_048_575), (90, 0, 1)]:
        p = sk.abc_to_p(a, b, c)
        assert sk.p_to_ratio(*p) == pytest.approx(a + b / c, rel=1e-15)
    regs, f = _plan(7.040150e6)
    m = bytearray(256)
    for k, v in regs.items():
        m[k] = v
    out = sk.decode(m, 25e6)
    assert out[0]["enabled"] and out[0]["f"] == pytest.approx(f, rel=1e-12)
    assert abs(f - 7.040150e6) < 0.03  # 20-bit fraction: half an LSB is 0.027 Hz here
    assert not out[1]["enabled"] and not out[0]["problems"]
    m[29] = m[30] = 0  # PLLA P1 = 0: ratio (0 + 512) / 128 = 4, VCO 100 MHz
    assert any("VCO" in p for p in sk.decode(m, 25e6)[0]["problems"])


def test_square_harmonics():
    # 50 % duty: odd harmonics 2 Vpp / (n pi), even ones zero
    assert sk.square_harmonic(1, 3.3) == pytest.approx(2 * 3.3 / np.pi)
    assert sk.square_harmonic(3, 3.3) == pytest.approx(2 * 3.3 / (3 * np.pi))
    assert sk.square_harmonic(2, 3.3) == pytest.approx(0.0, abs=1e-15)
    assert sk.square_harmonic(2, 3.3, duty=0.45) > 0.2


def test_si5351_programmed_over_i2c_drives_rf(tmp_path):
    f0 = 7.040150e6
    regs, f_exact = _plan(f0)

    async def script(i2c):
        for k in sorted(regs, key=lambda k: (k == 3, k)):  # enable the output last
            await i2c.write(0x60, bytes([k, regs[k]]))

    c = Circuit("si")
    c.add(Ctl("m", SCL="scl", SDA="sda", script=script, rate=400e3))
    c.add(Pull("RSCL", y="scl", rail="vcc"))
    c.add(Pull("RSDA", y="sda", rail="vcc"))
    c.add(sk.Si5351A("U3", SCL="scl", SDA="sda", VDD="vcc", VDDO="vcc", GND="GND",
                     CLK0="clk0", tones={"CLK0": [f0, 2 * f0, 3 * f0]}))
    c.add(RFLoad("LOAD", inp="clk0"))
    res = c.run(4e-3)
    u = res.block("U3")
    t_on = u.timeline()[-1][0]
    assert 0 < t_on < 4e-3 and not u.problems(min_dwell=1e-4, stop=4e-3) and u.frequency("CLK0", 4e-3) == pytest.approx(f_exact, rel=1e-12)
    assert u.frequency("CLK0", t_on / 2) == 0.0
    rf = res.rf
    p1 = rf.dbm("clk0", f=f0).y
    # 50 ohm source into 50 ohm: fundamental EMF 2 VDDO / pi, half of it across the load
    v = 2 * 3.3 / np.pi / 2 * abs(np.sinc(f_exact * 1e-9 / 0.6))
    assert p1[-1] == pytest.approx(10 * np.log10(v**2 / 100 / 1e-3), abs=1e-6)
    assert p1[0] < -200  # off before programming
    p3 = rf.dbm("clk0", f=3 * f0).y[-1]
    edge = np.sinc(f_exact * 1e-9 / 0.6) / np.sinc(3 * f_exact * 1e-9 / 0.6)
    assert p1[-1] - p3 == pytest.approx(20 * np.log10(3 * edge), abs=1e-6)
    assert rf.dbm("clk0", f=2 * f0).y[-1] < -200  # 50 % duty: no even harmonic
    # its frequency error is saved with the run, and starts once the output is on
    name = "U3 CLK0 offset from 7.04015 MHz"
    t, y = res.block("U3").extra_signals(4e-3)[name[3:]][:2]
    assert t[0] >= t_on and t[-1] == 4e-3 and y == pytest.approx([f_exact - f0] * len(y), abs=1e-6)
    from quirket.results import load, save

    w, unit = load(save(res, tmp_path / "r.qres")).series[name]
    assert unit == "Hz" and w.y[-1] == pytest.approx(f_exact - f0, abs=1e-6)


def test_si5351_offset_skips_brief_settings():
    u = sk.Si5351A("U3", tones={"CLK1": [10e6, 30e6]})
    on = lambda f: [{"enabled": f > 0, "f": f}] * 3
    u._timeline = [(0.0, on(0.0)), (0.1, on(10e6 + 1)), (0.2, on(10e6 + 900)), (0.2001, on(10e6 + 4))]
    out = u.extra_signals(0.5)
    assert out["CLK1 offset from 10 MHz"] == ([0.1, 0.2, 0.2001, 0.5], [1, 1, 4, 4], "Hz")
    assert out["CLK1 offset from 30 MHz"][1] == [3, 3, 12, 12]


# ATmega328P -------------------------------------------------------------------------------------
from quirket.parts.microchip import ATmega328P, atmega328_max_clock, twi_bit_rate


def test_atmega328_speed_grade_and_twi_rate():
    assert atmega328_max_clock(3.3) == pytest.approx(10e6 + 10e6 * 0.6 / 1.8)
    assert atmega328_max_clock(5.0) == 20e6 and atmega328_max_clock(1.7) == 0.0
    assert twi_bit_rate(16e6, 100e3) == (72, 100e3)
    twbr, rate = twi_bit_rate(16e6, 400e3)
    assert twbr == 12 and rate == pytest.approx(400e3)


def test_atmega328_firmware_programs_si5351_and_gpio():
    regs, f_exact = _plan(14.0971e6)

    async def fw(mcu):
        mcu.twi_init(100e3)
        mcu.out("PC0", 0)
        for k in sorted(regs, key=lambda k: (k == 3, k)):
            await mcu.twi.write(0x60, bytes([k, regs[k]]))
        r = await mcu.twi.write_read(0x60, bytes([16]), 1)
        mcu.readback = bytes(r.data)
        mcu.out("PC0", 1)
        await mcu.wait(1e-4)
        mcu.out("PC0", "input")

    c = Circuit("mcu")
    c.add(ATmega328P("U2", PC4="sda", PC5="scl", PC0="led", VCC="vcc", GND="GND", firmware=fw))
    c.add(Pull("R12", y="sda", rail="vcc"))
    c.add(Pull("R13", y="scl", rail="vcc"))
    c.add(sk.Si5351A("U3", SCL="scl", SDA="sda", VDD="vcc", VDDO="vcc", GND="GND", CLK0="clk"))
    res = c.run(10e-3)
    u2, u3 = res.block("U2"), res.block("U3")
    assert u2.twbr == 72 and u2.readback == bytes([regs[16]])
    assert u3.frequency("CLK0", 10e-3) == pytest.approx(f_exact, rel=1e-12)
    ev = res.d("led").events
    assert [lv for _, lv in ev][-3:] == [0, 1, "Z"]


# app fixes found by the trial -------------------------------------------------------------------
from quirket.blocks import Capacitor, Resistor
from quirket.core.circuit import floating_nets
from quirket.rf.blocks import RFSource


def test_floating_net_is_tied_and_runs():
    """A coupling capacitor whose far side is left out leaves a net with no DC path; the
    transient ties it through RSHUNT instead of failing on a singular matrix."""
    c = Circuit("float")
    c.add(Ramp("src"))
    c.add(Capacitor("C1", "vin", "x", 100e-9))
    c.add(Capacitor("C2", "x", "y", 100e-9))  # x and y: an island of capacitors
    assert floating_nets(c._elaborate() or c._elements) == ["x", "y"]
    r = c.run(1e-3, record="all")
    assert c.floating == ["x", "y"]
    # charge sharing: x follows vin through C1 against C2's series path to an open node
    assert abs(r.v("y").y[-1] - r.v("x").y[-1]) < 1e-3


def test_sparams_port_replaces_rf_termination_on_its_net():
    """A source's own termination does not load a port put on the same net (as a VNA cable
    replaces the generator); a termination elsewhere still loads the network."""
    c = Circuit("p")
    c.add(RFSource("SRC", out="a", f=10e6))
    c.add(Resistor("R1", "a", "b", 50.0))
    c.add(RFLoad("LOAD", inp="b"))
    s = c.sparams([10e6], ["a", "b"])
    # a bare 50 ohm series resistor between 50 ohm ports: S21 = 2 z0 / (2 z0 + R) = 2/3
    assert abs(s.s[0, 1, 0]) == pytest.approx(2 / 3, rel=1e-6)
    s1 = c.sparams([10e6], ["a"])  # the load at b stays: S11 of 100 ohm = 1/3
    assert s1.s[0, 0, 0].real == pytest.approx(1 / 3, rel=1e-6)
    from quirket.io import ngspice

    if ngspice.available():
        ref = ngspice.sparams(c, ["a", "b"], 10e6, 10e6, 1)
        assert abs(ref.s[0, 1, 0]) == pytest.approx(2 / 3, rel=1e-6)


def test_regulator_output_is_a_rail_for_pull_ups(tmp_path):
    """A pull-up to a regulator's output becomes a digital pull (RAIL_PINS)."""
    from quirket.library import bridge_pull_resistors

    c = Circuit("r")
    c.add(AP1117("U1", VIN="vbus", VOUT="3v3", GND="GND"))
    c.add(Regs("s", SCL="scl", SDA="sda"))
    c.add(Resistor("R12", "sda", "3v3", 4.7e3))
    rails = ("GND", *[blk._nets[p] for blk in c.blocks.values() for p in getattr(blk, "RAIL_PINS", ())])
    assert rails == ("GND", "3v3")
    assert bridge_pull_resistors(c, rails) == ["R12"]


def test_library_maps_the_new_parts():
    from quirket.io.kicad import Component
    from quirket.library import LIBRARY, default_rules

    rules = default_rules()

    def rule_for(value, ref):
        comp = Component(ref=ref, value=value, lib="", part=value, footprint="", fields={}, pins={})
        return next(r.name for r in rules if r.match(comp))

    assert rule_for("Si5351A", "U3") == "part library"
    assert rule_for("ATMEGA328-AU", "U2") == "part library"
    assert rule_for("AP1117-33", "U1") == "part library"
    assert rule_for("ASE-25MHz", "X1") == "crystal"  # X is a connector prefix too
    assert rule_for("R", "R8") == "no value"
    comp = Component(ref="R8", value="R", lib="Device", part="R", footprint="", fields={}, pins={})
    with_value = default_rules({"R8": {"r": 330.0}})
    assert next(r.name for r in with_value if r.match(comp)) == "passive"
    blk = LIBRARY["AP1117-33"].make("U1", {"1": "GND", "2": "3v3", "3": "vbus"})[0]
    assert blk.vout == 3.3 and blk._nets["VIN"] == "vbus"
