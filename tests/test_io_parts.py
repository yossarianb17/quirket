"""I2C peripherals, logic and switches for the fourth outside-board trial (vault note "App - outside board
trial", fourth trial): PCA9554A, MCP4725, 24CW640 behind a BSS138 level shifter, run from a
bench I2C script; SN74LVC1G00, AS169-73, and the onsemi / Microne regulators."""

import numpy as np
import pytest

from quirket.bench import Bench, apply_drives, waveform
from quirket.blocks import Resistor, VSource
from quirket.core.circuit import Circuit
from quirket.digital.i2c import parse_script
from quirket.library import (
    LIBRARY,
    bridge_analog_inputs,
    bridge_analog_outputs,
    bridge_pull_resistors,
    tie_rail_inputs,
)
from quirket.parts.discretes import BSS138
from quirket.parts.microchip import EEPROM24CW, MCP4725
from quirket.parts.microne import ME6211
from quirket.parts.onsemi import MC78M00, NCP1117
from quirket.parts.skyworks import AS169_73
from quirket.parts.ti import PCA9554A, SN74LVC1G00

RAILS = ("GND", "v33", "v5")


def _bus(script, stop_extra=0.0):
    c = Circuit("io")
    c.add(VSource("V33", p="v33", n="GND", dc=3.3))
    c.add(VSource("V5", p="v5", n="GND", dc=5.0))
    for k, (net, rail) in enumerate((("scl3", "v33"), ("sda3", "v33"), ("scl5", "v5"),
                                     ("sda5", "v5"))):
        c.add(Resistor(f"R{k}", a=rail, b=net, r=4.7e3))
    c.add(BSS138("Q1", G="v33", S="scl3", D="scl5"))
    c.add(BSS138("Q2", G="v33", S="sda3", D="sda5"))
    c.add(PCA9554A("U1", A0="GND", A1="GND", A2="GND", P7="ptt", P0="p0", GND="GND",
                   VCC="v33", SCL="scl3", SDA="sda3"))
    c.add(EEPROM24CW("U2", SCL="scl3", SDA="sda3", VCC="v33", VSS="GND", t_wc=200e-6))  # 5 ms max: shortened for the run time
    c.add(MCP4725("U3", VOUT="dac", VSS="GND", VDD="v5", SDA="sda5", SCL="scl5", A0="GND"))
    c.add(Resistor("RL", a="dac", b="GND", r=10e3))
    bench = Bench("b", drive={"scl3": {"i2c": script, "sda": "sda3", "rate": 100e3}})
    stop = waveform(bench.drive["scl3"], 0.0)[-1][0] + 20e-6 + stop_extra
    apply_drives(c, bench, stop)
    tie_rail_inputs(c, RAILS)
    bridge_analog_outputs(c, RAILS)
    bridge_analog_inputs(c)
    bridge_pull_resistors(c, RAILS)
    return c, stop


def test_parse_script():
    assert parse_script("38: 03 7F; 50: 00 10 / 4; wait 5e-3; 62 / 5") == [
        ("w", 0x38, b"\x03\x7f"), ("wr", 0x50, b"\x00\x10", 4), ("wait", 5e-3), ("r", 0x62, 5)]
    with pytest.raises(ValueError, match="7-bit"):
        parse_script("90: 00")


def test_i2c_parts_answer_at_their_addresses_through_the_shifter():
    script = ("38: 03 7E; 38: 01 80; 38: 00 / 1; 50: 00 10 AA 55; 50 / 1; wait 0.25e-3; "
              "50: 00 10 / 2; 62: 08 00; 62 / 5; 63: 00")
    c, stop = _bus(script)
    r = c.run(stop, max_step=1e-6)
    log = c.blocks["BENCH_scl3"].log
    assert not c.blocks["BENCH_scl3"].error
    # a write-then-read step logs two transfers
    assert [(tr.address, tr.read) for tr in log] == [
        (0x38, False), (0x38, False), (0x38, False), (0x38, True), (0x50, False), (0x50, True),
        (0x50, False), (0x50, True), (0x62, False), (0x62, True), (0x63, False)]
    ok = [tr.ok for tr in log]
    # the EEPROM NACKs its address during its write cycle (ACK polling), then reads back
    assert ok == [True] * 5 + [False] + [True] * 4 + [False]  # nobody at 0x63
    assert bytes(log[7].data) == b"\xaa\x55"
    # PCA9554A: P0 an output driven low, P1-P6 inputs pulled high, P7 an output set high
    assert log[3].data[0] == 0xFE and c.blocks["U1"].regs[1] == 0x80
    # MCP4725 fast write 0x800, read back: status (ready, POR, PD 00), DAC register 0x800
    assert bytes(log[9].data[:3]) == bytes([0xC0, 0x80, 0x00])
    dac = r.v("dac")
    assert float(dac.y[-1]) == pytest.approx(5.0 * 0x800 / 4096, abs=0.01)
    ptt = r.d("ptt")
    assert ptt.events[-1][1] == 1


def test_mcp4725_slews_and_powers_down():
    c, stop = _bus("62: 0F FF; wait 20e-6; 62: 20 00", stop_extra=10e-6)
    r = c.run(stop, max_step=0.2e-6)
    u = c.blocks["U3"]
    t_full = next(t for t, code, pd in u.history if code == 0xFFF)
    v = r.v("dac")
    # 2.5 V to 5 V at 0.55 V/us takes 4.5 us; 1 ohm out into 10k
    assert float(np.interp(t_full + 2e-6, v.t, v.y)) == pytest.approx(2.5 + 1.1, abs=0.05)
    assert float(np.interp(t_full + 6e-6, v.t, v.y)) == pytest.approx(5.0, abs=0.01)
    # PD 10: 100k to ground, the amplifier off
    assert u.pd == 2 and float(v.y[-1]) < 0.01


def test_nand_and_rf_switch():
    c = Circuit("g")
    c.add(VSource("V33", p="v33", n="GND", dc=3.3))
    c.add(VSource("VA", p="a", n="GND", pwl=[(0, 0), (1e-6, 0), (1.01e-6, 3.3)]))
    c.add(SN74LVC1G00("U1", A="a", B="a", Y="yn", VCC="v33", GND="GND"))
    c.add(AS169_73("U2", J1="rfc", J2="rf2", J3="rf3", V1="a", V2="yn", GND="GND"))
    c.add(VSource("VS", p="src", n="GND", dc=1.0))
    c.add(Resistor("RS", a="src", b="rfc", r=50))
    c.add(Resistor("R2", a="rf2", b="GND", r=50))
    c.add(Resistor("R3", a="rf3", b="GND", r=50))
    bridge_analog_outputs(c, ("GND", "v33"))
    bridge_analog_inputs(c)
    r = c.run(2e-6, max_step=5e-9)
    # before 1 us: V1 low, V2 high -> J1-J2; after: J1-J3. 0.3 dB loss, 25 dB isolation
    def at(net, t):
        w = r.v(net)
        return float(np.interp(t, w.t, w.y))
    assert 20 * np.log10(at("rf2", 0.9e-6) / 0.5) == pytest.approx(-0.3, abs=0.01)
    assert 20 * np.log10(at("rf3", 0.9e-6) / 0.5) == pytest.approx(-25.0, abs=0.01)
    assert 20 * np.log10(at("rf3", 1.9e-6) / 0.5) == pytest.approx(-0.3, abs=0.01)
    assert not c.blocks["U2"].problems()


@pytest.mark.parametrize("cls, pins, vin, load, vout", [
    (NCP1117, {"IN": "i", "OUT": "o", "GND": "GND"}, 13.8, 0.1, 5.0 - 0.1 * 6.7e-3 / 0.8),
    (MC78M00, {"IN": "i", "OUT": "o", "GND": "GND"}, 13.8, 0.2, 8.0 - 0.2 * 25e-3 / 0.495),
    (ME6211, {"VIN": "i", "VOUT": "o", "VSS": "GND"}, 5.0, 0.05, 3.3 - 0.05 * 9e-3 / 0.099),
    (ME6211, {"VIN": "i", "VOUT": "o", "VSS": "GND"}, 3.3, 0.1, 3.3 - 0.12 - 0.1 * 9e-3 / 0.099),
])
def test_regulators(cls, pins, vin, load, vout):
    c = Circuit("reg")
    c.add(VSource("VIN", p="i", n="GND", dc=vin))
    c.add(cls("U1", **pins))
    from quirket.blocks import ISource
    c.add(ISource("IL", p="o", n="GND", dc=load))
    r = c.run(1e-6)
    assert float(r.v("o").y[-1]) == pytest.approx(vout, abs=0.01)


def test_library_maps_the_new_parts():
    for name in ("MMBT3904", "2SC3357", "BSS138", "SI2369DS", "SN74LVC1G00", "PCA9554A",
                 "MCP4725", "24CW640", "AS169-73", "NCP1117-5.0", "MC78M08", "ME6211A33"):
        assert name.upper() in LIBRARY


def test_sparams_linearise_the_run_at_a_time():
    """A switch that closes at 1 us: S21 read from the run at 0.5 us and at 1.5 us."""
    from quirket.core.block import Analog, Block, Digital
    from quirket.digital import Pattern

    class Sw(Block):
        a = Analog()
        b = Analog()
        c = Digital()

        def build(self, b):
            self.sw = b.switch(self.a, self.b, 1.0, 0.0, 1e-9)

        @Block.on(c)
        def flip(self, level, t):
            self.sw.set(level)

    c = Circuit("s")
    c.add(Pattern("P", OUT="ctl", init=0, times=(1e-6,), levels=(1,)))
    c.add(Sw("S", a="p1", b="p2", c="ctl"))
    c.add(Resistor("R1", a="p1", b="GND", r=1e6))
    r = c.run(2e-6, record="all")
    s_off = c.sparams([10e6], ["p1", "p2"], at=0.5e-6, result=r).s[0, 1, 0]
    s_on = c.sparams([10e6], ["p1", "p2"], at=1.5e-6, result=r).s[0, 1, 0]
    assert abs(s_off) < 1e-6 and abs(s_on) == pytest.approx(100 / 101, rel=1e-3)


def test_ferrite_transformer_from_complex_permeability():
    from quirket.parts.coils import Transformer

    t = Transformer("T", P1="a", P2="b", S1="c", S2="d", ratio=1, turns=5, al=350e-9,
                    mu_i=800, mu=(74.9, 162.1), f_core=45e6)
    lp, rc = t.magnetising()
    w = 2 * np.pi * 45e6
    z_series = 1j * w * 350e-9 / 800 * 25 * (74.9 - 162.1j)
    z_par = 1 / (1 / rc + 1 / (1j * w * lp))
    assert z_par == pytest.approx(z_series, rel=1e-9)


def test_logic_input_takes_the_strictest_thresholds():
    c = Circuit("th")
    c.add(VSource("V", p="n", n="GND", dc=1.0))
    c.add(SN74LVC1G00("U1", A="n", B="n", Y="y1", VCC="v", GND="GND"))
    c.add(PCA9554A("U2", SCL="n", SDA="sda", VCC="v", GND="GND"))
    bridge_analog_inputs(c)
    li = c.blocks["IN_n"]
    assert li.v_ih == pytest.approx(0.7 * 3.3) and li.v_il == pytest.approx(0.8)


def test_i2c_drive_is_checked_when_the_bench_loads():
    with pytest.raises(ValueError, match="7-bit"):
        Bench.from_config("b", {"drive": {"SCL": {"i2c": "90: 00", "sda": "SDA"}}})
    with pytest.raises(ValueError, match="sda"):
        Bench.from_config("b", {"drive": {"SCL": {"i2c": "38: 00"}}})
