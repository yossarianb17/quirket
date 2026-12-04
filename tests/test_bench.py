"""Test benches: drives built from quirket.toml, applied to any circuit (no board knowledge)."""

from __future__ import annotations

from itertools import pairwise

import numpy as np
import pytest

from quirket.bench import Bench, apply_drives, benches, pick, waveform
from quirket.blocks import Resistor
from quirket.core.circuit import Circuit
from quirket.digital import UartRx


def test_waveforms_follow_their_definitions():
    """Reference: the definitions themselves (clock period and duty, NRZ bit times, 8N1 frame
    of uart_frame); exact."""
    assert waveform(1.8, 1e-6) == [(0.0, 1.8)]
    clk = waveform({"clock": 1e6, "high": 3.3, "rise": 1e-9}, 3e-6)
    rises = [t for (t, v), (_t2, v2) in pairwise(clk) if v == 0 and v2 == 3.3]
    assert np.allclose(np.diff(rises), 1e-6) and len(rises) == 4
    bits = waveform({"bits": "0110", "rate": 1e6, "high": 1.0, "rise": 0.0}, 0)
    assert bits == [(0.0, 0.0), (1e-6, 0.0), (1e-6, 1.0), (3e-6, 1.0), (3e-6, 0.0)]
    u = waveform({"uart": "01", "baud": 1e6, "high": 1.0, "rise": 0.0}, 0)
    # 2 idle bits high, start bit at 2 us, LSB 1 for 1 us, then zeros, stop bit high at 11 us
    assert u[:5] == [(0.0, 1.0), (2e-6, 1.0), (2e-6, 0.0), (3e-6, 0.0), (3e-6, 1.0)]
    assert u[-1] == (11e-6, 1.0)
    for bad in ({"clock": 0}, {"bits": "012", "rate": 1}, {"uart": "zz", "baud": 1},
                {"pwl": [[1, 0], [0, 1]]}, {"dc": 1, "pwl": [[0, 1]]}, {"bits": "01"}, "x"):
        with pytest.raises(ValueError):
            waveform(bad, 1e-6)


def test_a_uart_drive_on_a_logic_net_is_received():
    """A drive on a net with only digital pins becomes a digital pattern; a UART receiver on it
    decodes the bytes the bench sends. Reference: the bytes given; exact."""
    c = Circuit("t")
    rx = c.add(UartRx("RX", RXD="LINE", baud=1e6))
    b = Bench("u", drive={"LINE": {"uart": "48 69 a5", "baud": 1e6, "high": 3.3}})
    assert apply_drives(c, b, 40e-6) == ["BENCH_LINE"]
    assert type(c.blocks["BENCH_LINE"]).__name__ == "Pattern"
    c.run(40e-6)
    assert bytes(rx.received) == bytes.fromhex("48 69 a5")


def test_an_analog_drive_is_a_voltage_source():
    """A drive on an analog net is an ideal source to ground: a PWL step into a divider gives
    half the step. Reference: R1 = R2 divider ratio 0.5; tolerance 1e-6 relative."""
    c = Circuit("t")
    c.add(Resistor("R1", "IN", "MID", 1e3))
    c.add(Resistor("R2", "MID", "GND", 1e3))
    b = Bench("a", drive={"IN": {"pwl": [[0, 0], [1e-6, 0], [1.1e-6, 2.0]]}})
    apply_drives(c, b, 3e-6)
    r = c.run(3e-6)
    assert abs(r.v("MID").at(2.5e-6) - 1.0) < 1e-6
    assert abs(r.v("MID").at(0.5e-6)) < 1e-6
    with pytest.raises(ValueError, match="no net 'NOPE'"):
        apply_drives(c, Bench("x", drive={"NOPE": 1.0}), 1e-6)


def test_benches_are_read_and_picked_from_the_project_config():
    cfg = {"run": {"bench": "b"},
           "bench": {"a": {"drive": {"N": 1.0}},
                     "b": {"settle": 5e-6, "stop": 1e-3, "params": {"U1": {"gain_db": 3}}}}}
    assert sorted(benches(cfg)) == ["a", "b"]
    assert pick(cfg, None).name == "b" and pick(cfg, "a").drive == {"N": 1.0}
    assert pick({}, None) is None
    b = pick(cfg, "")
    assert (b.settle, b.stop, b.params) == (5e-6, 1e-3, {"U1": {"gain_db": 3}})
    with pytest.raises(ValueError, match="unknown keys"):
        benches({"bench": {"c": {"drives": {}}}})
    with pytest.raises(ValueError, match="no bench 'z'"):
        pick(cfg, "z")


def test_a_bench_feeds_an_rf_signal_through_the_board():
    from quirket.bench import Bench, apply_drives, lanes
    from quirket.blocks import Resistor
    from quirket.core.circuit import Circuit

    drive = {"A": {"rf": 1e9, "dbm": [[0, -30], [1e-6, -30], [1.1e-6, -20]]}, "B": {"load": 50}}
    b = Bench.from_config("x", {"drive": drive})
    assert b.last_event() == pytest.approx(1.1e-6)
    assert [(r["kind"], r["unit"]) for r in lanes(drive, 2e-6)] == [("rf", "dBm"), ("load", "ohm")]
    c = Circuit("t")
    c.add(Resistor("R1", a="A", b="B", r=50.0))
    assert len(apply_drives(c, b, 2e-6)) == 2
    r = c.run(2e-6)
    # 50 ohm source, 50 ohm in series, 50 ohm load: two thirds of the matched voltage
    want = 20 * np.log10(2 / 3)
    assert float(r.rf.dbm("B").at(0.5e-6)) == pytest.approx(-30 + want, abs=0.01)
    assert float(r.rf.dbm("B").at(1.9e-6)) == pytest.approx(-20 + want, abs=0.01)


@pytest.mark.parametrize("spec, why", [
    ({"rf": 1e9}, "needs dbm"), ({"rf": 0, "dbm": 0}, "carrier"), ({"rf": 1e9, "dbm": "x"}, "not a number"),
    ({"rf": 1e9, "dbm": [[1, 0], [0, 0]]}, "must rise"), ({"load": 0}, "ohms"), ({"load": 50, "dc": 1}, "exactly one"),
    ({"rf": 1e9, "dbm": 0, "power": 3}, "no setting")])
def test_a_wrong_rf_drive_says_why(spec, why):
    from quirket.bench import Bench

    with pytest.raises(ValueError, match=why):
        Bench.from_config("x", {"drive": {"A": spec}})


def test_an_i2c_drive_is_drawn_as_its_transfers():
    """The app's timeline gets an I2C drive's transfers (start, end, what each sends), timed
    from the script, rate and delay, not a voltage: the board's pull-ups set the levels."""
    from quirket.bench import lanes

    (ln,) = lanes({"J1.5": {"i2c": "38: 01 00; wait 1e-3; 50: 00 / 2; 62 / 5", "sda": "J1.6",
                            "rate": 100e3, "delay": 50e-6}}, 3e-3)
    assert ln["kind"] == "i2c" and "pts" not in ln
    assert [b[2] for b in ln["bus"]] == ["38 W 01 00", "50 W 00 R 2", "62 R 5"]
    assert ln["bus"][0][:2] == pytest.approx([50e-6, 50e-6 + 30 / 100e3])  # 3 bytes, START, STOP
    assert ln["bus"][1][0] == pytest.approx(ln["bus"][0][1] + 1e-3)
    (bad,) = lanes({"J1.5": {"i2c": "38: 01"}}, 1e-3)
    assert "needs sda" in bad["error"]
