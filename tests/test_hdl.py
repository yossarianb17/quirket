"""HDL co-simulation (quirket.hdl): a part whose behaviour is its Verilog source, run by
Verilator under Quirket's clock. Tests that compile a design are skipped without Verilator."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from quirket import hdl as H
from quirket.blocks import Capacitor, Resistor, VSource
from quirket.core.block import Block, Digital, Param
from quirket.core.circuit import Circuit
from quirket.digital.protocols import monitor, transactor
from quirket.digital.sources import Pattern
from quirket.hdl import verilator
from quirket.hdl.io import pin_drive

FIX = Path(__file__).parent / "fixtures" / "hdl"
needs_verilator = pytest.mark.skipif(not verilator.available(),
                                     reason="Verilator and a C++ compiler are not installed")


@pytest.fixture(autouse=True)
def _cache(tmp_path_factory, monkeypatch):
    # one build cache for the whole session, apart from the user's
    monkeypatch.setenv("QUIRKET_HDL_CACHE", str(tmp_path_factory.getbasetemp() / "hdl-cache"))
    monkeypatch.delenv(H.USE_ENV, raising=False)


def counter(**kw):
    return H.hdl("counter", [str(FIX / "counter.sv")], **kw)


def bits(prefix, net, n=4):
    return {f"{prefix}[{k}]": f"{net}{k}" for k in range(n)}


def value(hist, nets, t):
    """The word on ``nets`` (LSB first) at time ``t`` from kernel histories."""
    v = 0
    for k, n in enumerate(nets):
        lv = 0
        for tt, x in hist.get(n, []):
            if tt <= t:
                lv = x
        v |= (lv == 1) << k
    return v


# --- no simulator needed -----------------------------------------------------------------------

def test_ports_are_read_from_the_verilated_header():
    hdr = """
    VL_IN8(&clk,0,0);
    VL_OUT16(&count,11,0);
    VL_IN(&addr,31,0);
    VL_OUT64(&ts,47,0);
    VL_INW(&key,127,0,4);
    VL_INOUT8(&sda,0,0);
    """
    ports = verilator.parse_ports(hdr)
    assert [(p.name, p.width, p.direction) for p in ports] == [
        ("clk", 1, "in"), ("count", 12, "out"), ("addr", 32, "in"), ("ts", 48, "out"),
        ("key", 128, "in"), ("sda", 1, "inout")]


def test_pin_names_match_ports_in_the_spellings_schematics_use():
    assert H.norm("led[3]") == H.norm("LED3") == H.norm("LED_3") == ["led3"]
    assert "rstn" in H.norm("~{RST}") and H.norm("rst_n") == ["rstn"]


def test_io_standards_give_thresholds_and_drive_from_the_table():
    d = pin_drive("LVCMOS33", drive=12, slew="fast")
    assert d["v_ih"] == 2.0 and d["v_il"] == 0.8
    assert d["r_oh"] == pytest.approx(0.4 / 12e-3) and d["t_out"] == 1e-9
    d18 = pin_drive("LVCMOS18", drive="24mA", slew="slow")
    assert d18["v_ih"] == pytest.approx(1.17) and d18["r_ol"] == pytest.approx(0.45 / 24e-3)
    with pytest.raises(ValueError, match="drives"):
        pin_drive("LVCMOS33", drive=24)
    with pytest.raises(ValueError, match="not in the table"):
        pin_drive("SSTL15")
    assert pin_drive(None, slew=None, v_ih=1.0, v_il=0.5) == {"v_ih": 1.0, "v_il": 0.5}


def test_without_the_simulator_a_part_uses_its_fallback_or_says_what_is_missing(monkeypatch):
    monkeypatch.setattr(verilator, "available", lambda: False)
    with pytest.raises(H.ToolMissing, match="no Python fallback"):
        counter().block_class()
    with pytest.warns(UserWarning, match="fallback"):
        assert counter(fallback=CounterModel).block_class() is CounterModel


def test_the_fallback_can_be_forced_for_a_cross_check(monkeypatch):
    monkeypatch.setenv(H.USE_ENV, "fallback")
    assert counter(fallback=CounterModel).block_class() is CounterModel


# --- a Python model of counter.sv (the fallback the cross-check compares) ------------------------

class CounterModel(Block):
    """counter.sv in Python: count up on rising clk while en, async active-low reset."""

    clk = Digital()
    rst_n = Digital()
    en = Digital()
    wrap = Digital(out=True)
    t_co = Param(1e-9, "s", "output delay")
    W = 4

    async def process(self):
        self.q, self.last_clk = 0, 0
        self._out()

    def _out(self):
        for k in range(self.W):
            self.pin(f"count[{k}]").set((self.q >> k) & 1, after=self.t_co)
        en = self.en.value == 1
        self.wrap.set(int(en and self.q == 2 ** self.W - 1), after=self.t_co)

    @Block.on(clk)
    def _clk(self, level, t):
        if level == 1 and self.rst_n.value == 1 and self.en.value == 1:
            self.q = (self.q + 1) % 2 ** self.W
        self._out()

    @Block.on(rst_n)
    def _rst(self, level, t):
        if level == 0:
            self.q = 0
        self._out()

    @Block.on(en)
    def _en(self, level, t):
        self._out()


for _k in range(4):
    _p = Digital(out=True)
    _p.__set_name__(CounterModel, f"count[{_k}]")
    setattr(CounterModel, f"count[{_k}]", _p)


def clock(name, net, f, n, t0=0.0):
    half = 0.5 / f
    times = [t0 + half * (k + 1) for k in range(2 * n)]
    return Pattern(name, OUT=net, init=0, times=times, levels=[(k + 1) % 2 for k in range(2 * n)])


# --- with Verilator ------------------------------------------------------------------------------

@needs_verilator
def test_a_counter_counts_on_its_own_clock_and_saves_internal_signals(tmp_path):
    from quirket import results

    m = counter(clocks={"clk": 10e6}, tie={"rst_n": 1, "en": 1}, probes=["q"])
    cls = m.block_class()
    assert set(cls.pins()) == {"count[0]", "count[1]", "count[2]", "count[3]", "wrap"}
    c = Circuit()
    c.add(m.block("U1", **bits("count", "C"), wrap="WRAP"))
    res = c.run(2e-6)
    h = res.kernel.history
    nets = [f"C{k}" for k in range(4)]
    # rising edges at 50 ns + k * 100 ns; outputs t_co = 1 ns later
    for k in range(18):
        assert value(h, nets, 50e-9 + k * 100e-9 + 2e-9) == (k + 1) % 16
    assert [round(t * 1e9) for t, v in h["WRAP"] if v == 1] == [1451]
    path = results.save(res, tmp_path / "run.qres")
    saved = results.load(path)
    names = [s["name"] for s in saved.info["series"]]
    assert "U1 q" in names


@needs_verilator
def test_builds_are_cached_by_source_hash(tmp_path):
    src = tmp_path / "counter.sv"
    src.write_text((FIX / "counter.sv").read_text())
    m1 = H.hdl("counter", [str(src)])
    lib1 = m1.compile().lib
    assert H.hdl("counter", [str(src)]).compile().lib == lib1  # same sources: same build
    assert H.hdl("counter", [str(src)], params={"W": 6}).compile().ports["count"].width == 6
    src.write_text(src.read_text() + "\n// edited\n")
    assert H.hdl("counter", [str(src)]).compile().lib != lib1


@needs_verilator
def test_two_instances_of_one_design_keep_their_own_state():
    m = counter(tie={"rst_n": 1})
    c = Circuit()
    c.add(clock("CK", "CLK", 10e6, 10))
    c.add(Pattern("EA", OUT="ENA", init=1))
    c.add(Pattern("EB", OUT="ENB", init=0, times=[500e-9], levels=[1]))
    c.add(m.block("A", clk="CLK", en="ENA", **bits("count", "A")))
    c.add(m.block("B", clk="CLK", en="ENB", **bits("count", "B")))
    h = c.run(1.05e-6).kernel.history
    assert value(h, [f"A{k}" for k in range(4)], 1.04e-6) == 10
    assert value(h, [f"B{k}" for k in range(4)], 1.04e-6) == 5


@needs_verilator
def test_the_hdl_and_its_python_model_agree_on_one_bench():
    m = counter(fallback=CounterModel)

    def build(use):
        c = Circuit()
        c.add(clock("CK", "CLK", 20e6, 40))
        c.add(Pattern("R", OUT="NRST", init=0, times=[120e-9], levels=[1]))
        c.add(Pattern("E", OUT="EN", init=1, times=[600e-9, 900e-9], levels=[0, 1]))
        c.add(m.block("U1", use=use, clk="CLK", rst_n="NRST", en="EN", wrap="WRAP",
                      **bits("count", "Q")))
        return c

    rep = H.cross_check(build, 2e-6, nets=[*(f"Q{k}" for k in range(4)), "WRAP"])
    assert rep["ok"], rep["mismatches"]
    assert len(rep["runs"][0].kernel.history["Q0"]) > 20


@needs_verilator
def test_streams_carry_bytes_between_protocol_models_and_the_design():
    clk = {"clk": 10e6}
    rx = H.hdl("uart_rx", [str(FIX / "uart_rx.sv")], clocks=clk, params={"CLKS_PER_BIT": 8},
               probes=["state"], streams={"OUT": {"dir": "out", "data": "m_data",
                                                  "valid": "m_valid", "clock": "clk",
                                                  "kind": "byte"}})
    tx = H.hdl("uart_tx", [str(FIX / "uart_tx.sv")], clocks=clk, params={"CLKS_PER_BIT": 8},
               streams={"IN": {"dir": "in", "data": "s_data", "valid": "s_valid",
                               "ready": "s_ready", "clock": "clk"}})
    assert set(rx.block_class().pins()) == {"rst_n", "rx", "OUT"}
    c = Circuit()
    c.add(Pattern("RST", OUT="NRST", init=0, times=[200e-9], levels=[1]))
    c.add(transactor("uart")("HOST", TX="RXD", baud=1.25e6, script="48 69 21 00 FF",
                             start_at=1e-6))
    c.add(rx.block("U1", rst_n="NRST", rx="RXD", OUT="LOOP"))
    c.add(tx.block("U2", rst_n="NRST", tx="TXD", IN="LOOP"))
    c.add(monitor("uart")("MON", TX="TXD", baud=1.25e6))
    res = c.run(80e-6)
    loop = res.kernel.transactions["LOOP"]
    assert [x.data for x in loop] == [b"H", b"i", b"!", b"\x00", b"\xff"]
    assert all(x.kind == "byte" and x.sender == "U1.OUT" for x in loop)
    assert b"".join(x.data for x in c.blocks["MON"].decoded) == b"Hi!\x00\xff"
    # the FSM state probe went through all four states
    states = {v for _, v in c.blocks["U1"]._probe_hist["state"]}
    assert states == {0, 1, 2, 3}
    # pure logic: the analog solve was never cut by the thousands of clock events
    assert res.stats["digital_events"] > 1500 and res.stats["cut_steps"] == 0


@needs_verilator
def test_a_whole_frame_streams_in_with_last():
    # an 8-bit stream into uart_tx: one transfer of several bytes, sent back to back
    tx = H.hdl("uart_tx", [str(FIX / "uart_tx.sv")], clocks={"clk": 10e6},
               params={"CLKS_PER_BIT": 8}, tie={"rst_n": 1},
               streams={"IN": {"dir": "in", "data": "s_data", "valid": "s_valid",
                               "ready": "s_ready", "clock": "clk"}})

    class Host(Block):
        from quirket.core.block import Bus as _Bus

        OUT = _Bus()

        async def process(self):
            await self.delay(1e-6)
            self.OUT.send(b"OK\n", kind="frame")

    c = Circuit()
    c.add(Host("H", OUT="B"))
    c.add(tx.block("U2", tx="TXD", IN="B"))
    c.add(monitor("uart")("MON", TX="TXD", baud=1.25e6))
    c.run(40e-6)
    assert b"".join(x.data for x in c.blocks["MON"].decoded) == b"OK\n"


@needs_verilator
def test_outputs_drive_analog_loads_with_their_io_standard():
    from quirket.library import bridge_analog_inputs, bridge_analog_outputs

    m = counter(clocks={"clk": 2e6}, tie={"rst_n": 1}, supplies=["VCCO"],
                io={"standard": "LVCMOS33", "drive": 12, "slew": "fast", "vcco": "VCCO"})
    c = Circuit()
    c.add(VSource("V1", p="V33", n="GND", dc=3.3))
    c.add(m.block("U1", VCCO="V33", en="EN", **bits("count", "Q")))
    c.add(Resistor("RL", a="Q0", b="GND", r=1e6))
    c.add(Capacitor("CL", a="Q0", b="GND", c=1e-9))
    # en: a 3.3 V step at t = 0 through a slow RC, read against LVCMOS33's 2.0 V threshold
    c.add(VSource("V2", p="VEN", n="GND", pwl=[(0, 0), (1e-12, 3.3)]))
    c.add(Resistor("RE", a="VEN", b="EN", r=1e3))
    c.add(Capacitor("CE", a="EN", b="GND", c=1e-9))
    assert bridge_analog_outputs(c, rails=["V33"]) == ["U1.count[0]"]
    assert bridge_analog_inputs(c) == ["U1.en"]
    out = c.blocks["OUT_U1_count[0]"]
    assert out.r_oh == pytest.approx(0.4 / 12e-3) and out.t_out == 1e-9
    assert c.blocks["IN_EN"].v_ih == 2.0
    res = c.run(2e-6, max_step=2e-9)
    # en crosses 2.0 V at -tau ln(1 - 2.0/3.3) = 0.932 us (tau = 1 us); the first clock edge
    # after that is 1.25 us, so Q0 rises at 1.25 us + t_co
    t_en = -1e-6 * math.log(1 - 2.0 / 3.3)
    t_edge = (math.floor(t_en / 0.5e-6 - 0.5) + 1.5) * 0.5e-6
    assert t_edge == pytest.approx(1.25e-6)
    w = res.v("Q0")
    t, y = np.asarray(w.t), np.asarray(w.y)
    assert y[t < t_edge].max() < 0.01
    tau = (0.4 / 12e-3) * 1e-9  # 33.3 ns: the pin's bound resistance into 1 nF
    t0 = t_edge + 1e-9 + 0.5e-9  # t_co, then half the 1 ns output transition
    v_tau = float(np.interp(t0 + tau, t, y))
    assert v_tau == pytest.approx(3.3 * (1 - math.exp(-1)), rel=0.03)


@needs_verilator
def test_tristate_outputs_follow_their_enable():
    src = FIX / "counter.sv"
    m = H.hdl("counter", [str(src)], clocks={"clk": 10e6}, tie={"rst_n": 1},
              enables={"count": "~wrap"})  # pins float while wrap is high
    c = Circuit()
    c.add(Pattern("E", OUT="EN", init=1))
    c.add(m.block("U1", en="EN", **bits("count", "Q")))
    h = c.run(1.6e-6).kernel.history
    assert ("Z" in [v for _, v in h["Q0"]])
    assert [round(t * 1e9) for t, v in h["Q0"] if v == "Z"] == [1451]


NET = """(export (version "E")
 (components (comp (ref "U1") (value "LCMXO2-256") (libsource (lib "fpga") (part "XO2")))
             (comp (ref "Y1") (value "osc")))
 (nets
  (net (code "1") (name "/CLK") (node (ref "U1") (pin "12") (pinfunction "PCLK0") (pintype "input"))
       (node (ref "Y1") (pin "1")))
  (net (code "2") (name "/NRST") (node (ref "U1") (pin "3") (pinfunction "~{RST}") (pintype "input")))
  (net (code "3") (name "/EN") (node (ref "U1") (pin "4") (pinfunction "EN") (pintype "input")))
  (net (code "4") (name "/LED0") (node (ref "U1") (pin "20") (pinfunction "COUNT0") (pintype "output")))
  (net (code "5") (name "/LED1") (node (ref "U1") (pin "21") (pinfunction "COUNT_1") (pintype "output")))
  (net (code "6") (name "/LED2") (node (ref "U1") (pin "22") (pinfunction "COUNT[2]") (pintype "output")))
  (net (code "7") (name "/LED3") (node (ref "U1") (pin "23") (pinfunction "COUNT3") (pintype "output")))
  (net (code "8") (name "/V33") (node (ref "U1") (pin "30") (pinfunction "VCCIO0") (pintype "power_in")))
  (net (code "9") (name "GND") (node (ref "U1") (pin "31") (pinfunction "GND") (pintype "power_in")))))
"""

TOML = """[board]
name = "hdl"
netlist = "b.net"

[[supply]]
name = "V3V3"
net = "V33"
volts = 3.3

[blocks]
Y1 = "skip"

[blocks.U1]
hdl = { top = "counter", sources = ["rtl/*.sv"], probes = ["q"] }
pins = { clk = "12" }
io = { standard = "LVCMOS33", drive = 8 }

[bench.count]
stop = 1.2e-6
[bench.count.drive]
CLK = { clock = 10e6 }
NRST = { pwl = [[0, 0], [100e-9, 0], [101e-9, 3.3]] }
EN = 3.3
"""


@needs_verilator
def test_a_kicad_board_maps_ports_to_pins_by_name(tmp_path):
    from quirket import project

    d = tmp_path / "hdlboard"
    (d / "rtl").mkdir(parents=True)
    (d / "rtl" / "counter.sv").write_text((FIX / "counter.sv").read_text())
    (d / "b.net").write_text(NET)
    (d / "quirket.toml").write_text(TOML)
    p = project.load(d / "quirket.toml")
    p.bench_name = "count"
    circuit, res = p.run()
    u1 = circuit.blocks["U1"]
    assert type(u1).__name__ == "HDL_counter" and u1._nets["clk"] == "CLK"
    assert {k: u1._nets[k] for k in ("count[0]", "count[2]")} == {"count[0]": "LED0",
                                                                    "count[2]": "LED2"}
    h = res.kernel.history
    leds = [f"LED{k}" for k in range(4)]
    assert value(h, leds, 1.19e-6) > 5
