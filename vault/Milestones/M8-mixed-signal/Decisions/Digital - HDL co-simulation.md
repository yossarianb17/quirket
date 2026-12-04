# Decisions: digital / HDL co-simulation

## 2026-12-04: An FPGA or CPLD runs its own HDL as a part model, Verilator under Quirket's clock

- **What:** `quirket.hdl`. `hdl(top=, sources=, sim="verilator", ...)` is a part model; the
  part keeps its board type, its pins are the top module's ports (a vector port one pin per
  bit, `name[k]`). On a KiCad board a port goes to the pin whose KiCad name matches it
  (`COUNT3`, `COUNT[3]`, `~{RST}` for `rst_n`; `Component.pin_names` from `pinfunction`),
  `pins` maps the rest. In quirket.toml: `[blocks.U3] hdl = {top, sources, ...}`, `io`,
  `pins`. Verilator compiles the design once into a shared library with a generated C shim
  (`q_new/q_set/q_get/q_eval/q_probe`, ctypes), cached by a hash of sources, includes,
  parameters, defines, arguments, Verilator version and shim. Narrow interface
  (`quirket.hdl.backend.Simulator`: set, get, eval, probe) so a VPI backend (GHDL, Icarus)
  can register later. Quirket owns time: the design settles once per instant after all input
  changes at that instant; outputs change `t_co` (default 1 ns, assumed) later; internal
  `clocks` and `tie` need no pins. Logic-only events ride the digital lane (stage A); an
  output meets analog parts through `LogicOutput` with its pin's I/O standard
  (`quirket.hdl.io`: LVCMOS33/25/18/15/12 thresholds and VOL/VOH-at-drive resistance from
  AMD DS181 v1.27 Table 8, slew times assumed), via a per-pin `Block.pin_io` hook in the
  bridges; inputs read against the same thresholds. `enables` makes tristate pins.
  `streams` map a `Bus` pin to a valid/ready/data(/last) handshake sampled on a clock's
  rising edge: words and frames go to protocol models (stage D) and other Bus parts without
  nets. `probes` save internal signals: 1-bit as digital traces `REF/sig`, wider as value
  series. Without Verilator a part uses its Python `fallback` (warned), or says what is
  missing; `cross_check(build, stop)` runs one bench through both; `QUIRKET_HDL=fallback`.
- **Why:** Gap 2 of [[M8-mixed-signal]]. The design itself is the best model of an FPGA's
  logic; re-writing it in Python is a second source of truth. Verilator is fast and common;
  stepping it per input change keeps one timeline with no lockstep or rollback.
  Alternatives: Verilator plus a VPI path for VHDL now (parked: interface left for it);
  ship a toolchain (rejected for now: Verilator is required, as Sam approved).
- **Evidence:** `src/quirket/hdl/`, `tests/test_hdl.py` (counter, UART RX to stream to UART
  TX through the UART transactor and monitor, two instances, build cache, KiCad pin mapping,
  analog drive and threshold, tristate, fallback cross-check), [[Run 20261204-m8-hdl]]:
  every edge within 1 ps of Icarus Verilog on the same RTL and stimulus.
- **Who decided:** Sam ("lets try that way", approving the proposed design: Verilator only,
  required, not shipped); interfaces and details Claude, confirmed: no.
- **Supersedes:** none
- **Open:** inout ports are treated as outputs (use `_i/_o/_oe` ports and `enables`); X and Z
  inputs read as `x_value` (Verilator is two-state); no timing (`--no-timing`): RTL delays
  are ignored; Windows needs Verilator from MSYS2 and is untested; IBIS drivers later.

## History
| date | decision | replaced because | who |
|---|---|---|---|
