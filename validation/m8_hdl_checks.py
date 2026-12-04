"""M8 stage HDL checks: does an HDL part co-simulated under Quirket's clock switch its pins
when an independent Verilog simulator says it does?

Reference: Icarus Verilog (``iverilog -g2012``), a separate event-driven simulator, running
the same RTL (``tests/fixtures/hdl``) from a Verilog testbench that applies the same stimulus
and prints every change of the compared signals in ps. Quirket runs the design through
Verilator (``quirket.hdl``); its outputs change ``t_co`` = 1 ns after the clock edge, so each
Quirket edge time minus 1 ns is compared. Tolerances, stated before the run:

H1 counter        counter.sv, external 20 MHz clock from a Pattern block, reset released at
                  120 ns, enable low 600-900 ns, 2 us: count[3:0] and wrap, same level sequence
                  on every bit, |dt| <= 1 ps.
H2 UART chain     uart_rx.sv -> stream (Bus) -> uart_tx.sv, internal 10 MHz clocks, 1.25 Mbaud
                  bytes 48 69 21 00 FF from the UART protocol transactor at 1 us: the TXD
                  pin, same level sequence, |dt| <= 1 ps; the bytes on the stream bus and the
                  bytes the UART monitor decodes equal the bytes sent.
H3 analog edge    count[0] as LVCMOS33 12 mA (DS181 v1.27 bound: 33.3 ohm) into 1 nF: the
                  voltage one RC after the edge vs 3.3 V (1 - 1/e), |rel| <= 0.03.
H4 cost           Reported: a cold Verilator build, a cached build, and run time per clock cycle.

Usage: python validation/m8_hdl_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures" / "hdl"
RUNS = ROOT / "validation" / "runs" / "M8-mixed-signal"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M8-mixed-signal" / "Runs"
T_CO = 1e-9


def commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def icarus(tb: str, sources, signals) -> dict:
    """Run a Verilog testbench; it prints ``<ps> <name> <bit>`` lines."""
    work = Path(tempfile.mkdtemp(prefix="m8hdl-"))
    (work / "tb.sv").write_text(tb)
    exe = work / "sim.vvp"
    r = subprocess.run(["iverilog", "-g2012", "-o", str(exe), str(work / "tb.sv"),
                        *map(str, sources)], capture_output=True, text=True, check=False)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    r = subprocess.run(["vvp", "-n", str(exe)], capture_output=True, text=True, check=True)
    out = {s: [] for s in signals}
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] in out:
            v = parts[2]
            out[parts[1]].append((int(parts[0]) * 1e-12, int(v) if v in "01" else v))
    return out


def changes(h):
    out = []
    for t, v in h:
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out


def compare(q, ref, skip_initial=True) -> tuple[bool, float, str]:
    """Quirket's edges (shifted by t_co) against the reference's; the value at t = 0 is the
    power-up state both start from and is not an edge."""
    a = [(t - T_CO, v) for t, v in changes(q)]
    # Icarus starts registers at 'x' (Verilator at 0): the first known level is power-up
    # state, not an edge, when it is the level Quirket starts from
    b = changes([x for x in ref if x[1] in (0, 1)])
    if a and b and b[0][1] == a[0][1]:
        b = b[1:]
    if skip_initial:
        a = [x for x in a if x[0] > 0]
        b = [x for x in b if x[0] > 0]
    if [v for _, v in a] != [v for _, v in b]:
        return False, float("inf"), f"levels differ ({len(a)} vs {len(b)} edges)"
    worst = max((abs(x - y) for (x, _), (y, _) in zip(a, b, strict=True)), default=0.0)
    return True, worst, f"{len(a)} edges"


def check_counter():
    from quirket.core.circuit import Circuit
    from quirket.digital.sources import Pattern
    from quirket.hdl import hdl

    m = hdl("counter", [str(FIX / "counter.sv")], t_co=T_CO)
    half = 25e-9
    n = 40
    c = Circuit()
    c.add(Pattern("CK", OUT="CLK", init=0, times=[half * (k + 1) for k in range(2 * n)],
                  levels=[(k + 1) % 2 for k in range(2 * n)]))
    c.add(Pattern("R", OUT="NRST", init=0, times=[120e-9], levels=[1]))
    c.add(Pattern("E", OUT="EN", init=1, times=[600e-9, 900e-9], levels=[0, 1]))
    c.add(m.block("U1", clk="CLK", rst_n="NRST", en="EN", wrap="WRAP",
                  **{f"count[{k}]": f"Q{k}" for k in range(4)}))
    res = c.run(2e-6)
    tb = """`timescale 1ps/1ps
module tb;
  logic clk = 0, rst_n = 0, en = 1;
  logic [3:0] count; logic wrap;
  counter dut(.clk(clk), .rst_n(rst_n), .en(en), .count(count), .wrap(wrap));
  initial begin repeat (80) #25000 clk = ~clk; end
  initial begin #120000 rst_n = 1; end
  initial begin #600000 en = 0; #300000 en = 1; end
  always @(count[0]) $display("%0t Q0 %b", $time, count[0]);
  always @(count[1]) $display("%0t Q1 %b", $time, count[1]);
  always @(count[2]) $display("%0t Q2 %b", $time, count[2]);
  always @(count[3]) $display("%0t Q3 %b", $time, count[3]);
  always @(wrap) $display("%0t WRAP %b", $time, wrap);
  initial begin #2000000 $finish; end
endmodule
"""
    nets = ["Q0", "Q1", "Q2", "Q3", "WRAP"]
    ref = icarus(tb, [FIX / "counter.sv"], nets)
    out = []
    for net in nets:
        ok, worst, note = compare(res.kernel.history[net], ref[net])
        out.append((net, ok and worst <= 1e-12, worst, note))
    return out


UART_BYTES = [0x48, 0x69, 0x21, 0x00, 0xFF]


def check_uart():
    from quirket.core.circuit import Circuit
    from quirket.digital.protocols import monitor, transactor
    from quirket.digital.sources import Pattern
    from quirket.hdl import hdl

    clk = {"clk": 10e6}
    rx = hdl("uart_rx", [str(FIX / "uart_rx.sv")], clocks=clk, params={"CLKS_PER_BIT": 8},
             t_co=T_CO, streams={"OUT": {"dir": "out", "data": "m_data", "valid": "m_valid",
                                         "clock": "clk", "kind": "byte"}})
    tx = hdl("uart_tx", [str(FIX / "uart_tx.sv")], clocks=clk, params={"CLKS_PER_BIT": 8},
             t_co=T_CO, streams={"IN": {"dir": "in", "data": "s_data", "valid": "s_valid",
                                        "ready": "s_ready", "clock": "clk"}})
    c = Circuit()
    c.add(Pattern("RST", OUT="NRST", init=0, times=[200e-9], levels=[1]))
    c.add(transactor("uart")("HOST", TX="RXD", baud=1.25e6,
                             script="; ".join(f"{b:02X}" for b in UART_BYTES), start_at=1e-6))
    c.add(rx.block("U1", rst_n="NRST", rx="RXD", OUT="LOOP"))
    c.add(tx.block("U2", rst_n="NRST", tx="TXD", IN="LOOP"))
    c.add(monitor("uart")("MON", TX="TXD", baud=1.25e6))
    t0 = time.perf_counter()
    res = c.run(80e-6)
    wall = time.perf_counter() - t0
    # the testbench: the transactor's timing (2 idle bits before each byte, 800 ns bits), and
    # the stream between the two designs as a valid/ready register stage on the same clock
    frames = "\n".join(f"    send(8'h{b:02X});" for b in UART_BYTES)
    tb = f"""`timescale 1ps/1ps
module tb;
  logic clk = 0, rst_n = 0, rxd = 1;
  logic [7:0] m_data; logic m_valid;
  logic [7:0] s_data = 0; logic s_valid = 0; logic s_ready; logic txd;
  uart_rx #(.CLKS_PER_BIT(8)) u1(.clk(clk), .rst_n(rst_n), .rx(rxd), .m_data(m_data), .m_valid(m_valid));
  uart_tx #(.CLKS_PER_BIT(8)) u2(.clk(clk), .rst_n(rst_n), .s_data(s_data), .s_valid(s_valid),
                                 .s_ready(s_ready), .tx(txd));
  initial forever #50000 clk = ~clk;
  initial #200000 rst_n = 1;
  // stream: a word valid at a rising edge goes into a FIFO; the head is offered to uart_tx
  logic [7:0] fifo[$];
  always @(posedge clk) begin
    if (s_valid && s_ready) begin void'(fifo.pop_front()); end
    if (m_valid) fifo.push_back(m_data);
    #1;  // after the edge, as Quirket feeds the next word once the edge has settled
    s_valid = fifo.size() > 0;
    s_data = fifo.size() > 0 ? fifo[0] : s_data;
  end
  task send(input [7:0] b);
    integer k;
    rxd = 1; #1600000;
    rxd = 0; #800000;
    for (k = 0; k < 8; k++) begin rxd = b[k]; #800000; end
    rxd = 1; #800000;
  endtask
  initial begin
    #1000000;
{frames}
  end
  always @(txd) $display("%0t TXD %b", $time, txd);
  initial begin #80000000 $finish; end
endmodule
"""
    ref = icarus(tb, [FIX / "uart_rx.sv", FIX / "uart_tx.sv"], ["TXD"])
    ok, worst, note = compare(res.kernel.history["TXD"], ref["TXD"])
    loop = [x.data for x in res.kernel.transactions["LOOP"]]
    mon = b"".join(x.data for x in c.blocks["MON"].decoded)
    bytes_ok = loop == [bytes([b]) for b in UART_BYTES] and mon == bytes(UART_BYTES)
    cycles = 80e-6 * 10e6 * 2  # two designs
    return [("TXD", ok and worst <= 1e-12, worst, note),
            ("bytes", bytes_ok, 0.0 if bytes_ok else float("inf"),
             f"stream {b''.join(loop).hex()} monitor {mon.hex()}")], wall / cycles


def check_analog():
    from quirket.blocks import Capacitor, Resistor, VSource
    from quirket.core.circuit import Circuit
    from quirket.digital.sources import Pattern
    from quirket.hdl import hdl
    from quirket.library import bridge_analog_outputs

    m = hdl("counter", [str(FIX / "counter.sv")], t_co=T_CO, tie={"rst_n": 1}, supplies=["VCCO"],
            io={"standard": "LVCMOS33", "drive": 12, "slew": "fast", "vcco": "VCCO"})
    c = Circuit()
    c.add(VSource("V1", p="V33", n="GND", dc=3.3))
    c.add(Pattern("CK", OUT="CLK", init=0, times=[0.5e-6, 1e-6], levels=[1, 0]))
    c.add(Pattern("E", OUT="EN", init=1))
    c.add(m.block("U1", VCCO="V33", clk="CLK", en="EN", **{"count[0]": "Q0"}))
    c.add(Resistor("RL", a="Q0", b="GND", r=1e6))
    c.add(Capacitor("CL", a="Q0", b="GND", c=1e-9))
    bridge_analog_outputs(c, rails=["V33"])
    res = c.run(1e-6, max_step=1e-9)
    w = res.v("Q0")
    tau = 0.4 / 12e-3 * 1e-9
    t0 = 0.5e-6 + T_CO + 0.5e-9
    v = float(np.interp(t0 + tau, np.asarray(w.t), np.asarray(w.y)))
    want = 3.3 * (1 - math.exp(-1))
    rel = abs(v - want) / want
    return [("Q0 at t0 + RC", rel <= 0.03, rel, f"{v:.4f} V vs {want:.4f} V")]


def check_cost():
    from quirket.hdl import hdl, verilator

    d = Path(tempfile.mkdtemp(prefix="m8hdl-cache-"))
    old = os.environ.get("QUIRKET_HDL_CACHE")
    os.environ["QUIRKET_HDL_CACHE"] = str(d)
    try:
        t0 = time.perf_counter()
        hdl("uart_rx", [str(FIX / "uart_rx.sv")]).compile()
        cold = time.perf_counter() - t0
        t0 = time.perf_counter()
        hdl("uart_rx", [str(FIX / "uart_rx.sv")]).compile()
        warm = time.perf_counter() - t0
    finally:
        if old is None:
            os.environ.pop("QUIRKET_HDL_CACHE", None)
        else:
            os.environ["QUIRKET_HDL_CACHE"] = old
        shutil.rmtree(d, ignore_errors=True)
    return cold, warm, verilator.version()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=f"{dt.datetime.now(dt.UTC):%Y%m%d}-m8-hdl")
    a = ap.parse_args()
    checks = []
    for name, ok, worst, note in check_counter():
        checks.append({"check": f"H1 counter {name}", "pass": ok, "worst": worst, "tol": 1e-12,
                       "note": f"{worst * 1e12:.3g} ps, {note}"})
    rows, per_cycle = check_uart()
    for name, ok, worst, note in rows:
        checks.append({"check": f"H2 UART {name}", "pass": ok, "worst": worst,
                       "tol": 1e-12 if name == "TXD" else 0,
                       "note": f"{worst * 1e12:.3g} ps, {note}" if name == "TXD" else note})
    for name, ok, worst, note in check_analog():
        checks.append({"check": f"H3 {name}", "pass": ok, "worst": worst, "tol": 0.03,
                       "note": f"{worst:.3%} ({note})"})
    cold, warm, ver = check_cost()
    checks.append({"check": "H4 cost", "pass": True, "worst": 0.0, "tol": None,
                   "note": f"cold build {cold:.1f} s, cached {warm * 1e3:.0f} ms, "
                           f"{per_cycle * 1e6:.1f} us per design clock cycle ({ver})"})
    passed = all(c["pass"] for c in checks)
    res = {"commit": commit(), "pass": passed, "checks": checks,
           "icarus": subprocess.run(["iverilog", "-V"], capture_output=True, text=True,
                                    check=False).stdout.splitlines()[0]}
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, indent=1, default=str))
    write_note(out, a.run_id, res)
    print((out / "run.md").read_text())
    return 0 if passed else 1


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:.0e}"
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        rows.append(f"| {c['check']} | {c['note']} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M8-mixed-signal", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: does an HDL part switch its pins when Icarus Verilog says it does?", "",
        "> Generated by `validation/m8_hdl_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Run by Verilator under Quirket's clock (`quirket.hdl`), with streams "
         "on Bus pins and protocol models around it, does RTL change its pins at the times "
         "an independent simulator gives, and does an output drive analog loads as its I/O "
         "standard says?"),
        "- **Setup:** `tests/fixtures/hdl` designs; benches in the script.",
        (f"- **Reference:** {r['icarus']} on the same RTL from a Verilog testbench with the "
         "same stimulus; an RC charging curve for H3."),
        "- **Tolerance (stated before the run):** per row, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict", "",
        ("All checks pass." if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)


if __name__ == "__main__":
    raise SystemExit(main())
