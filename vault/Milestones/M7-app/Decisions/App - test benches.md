---
milestone: M7-app
topic: test benches, the user-defined stimulus and starting state every app test runs in
confirmed: no
---
# App - test benches

Rule (Sam, 2026-12-02): the app is generic. It works for any test the engine can run and any
board it can import; the user defines board-specific behaviour in the project. See
[[Engineering rules]].

## 2026-12-02: Every test runs the board under a test bench the project defines

- **What:**
  - `quirket.toml` holds named benches, `[bench.NAME]`: `drive` (per net: volts, `pwl`,
    `clock`, `bits` or `prbs`, `uart`, with `high`, `low`, `delay`, `rise`, `duty`),
    `params` (part settings for the run), `fixture` and `stimulus` (as at top level),
    `settle` and `stop`, and `doc`. `[run] bench` names the default. Code: `src/quirket/bench.py`.
  - A drive on a net whose pins are all digital is a digital pattern (level 1 above half the
    drive's high level); on any other net, an ideal source to ground. RF nets are refused.
  - Every test that runs the board (transient, copper effect, verify, S-parameters, verify
    S-parameters, BER) has one "Test bench" field. Frequency-domain tests run the board for
    the bench's `settle` time and keep each stateful RF block's state (`rf_initial`).
  - The per-test `conditions` and `settle` fields are gone; a saved test that still gives
    `conditions` gets an error that points to benches.
  - Fixtures and stimulus can be the project's own functions (`type = "file.py:function"`);
    `arduino_mega`, `rs422_far_end` and `uart_prbs` are library entries.
  - Rev C: the Mega stays a top-level fixture (it is hardware the board needs); the PRBS
    firmware and the eight far ends moved to `[bench.prbs_loopback]`, the default. A system
    keeps its `fixtures = [...]` filter over bench fixtures too, and a `[[board]]` can name
    a `bench`. A system bench drives `board/NET` nets only.
  - The Tests tab lists the benches in each test and has a bench editor (name, what it does,
    settle, stop, default, drive rows). Part settings, fixtures and stimulus are edited in
    quirket.toml.
- **Why:** Sam: "while we do need to be able to set the state of the board for these tests,
  it must be generic to the board. it's like setting up a VHDL test-bench." The conditions
  field was a text box on three tests, DC only, and unusable in time-domain runs; rev C's
  stimulus types were hard-coded in `src/`.
- **Validation:** waveforms against their definitions, exact (`tests/test_bench.py`); a UART
  drive decoded by `UartRx`, bytes exact; a PWL drive into a divider, 1e-6 relative; the
  QPC6044 bench test, Rev. J 0.87 dB insertion loss and 66 dB isolation, 0.01 dB
  (`tests/test_app.py::test_sparams_in_the_state_a_test_bench_sets`); rev C through its default
  bench reproduces the M2 board (existing tests).
- **Who decided:** generic benches: Sam (words above). Format and code: Claude, confirmed: no.
- **Supersedes:** "Frequency-domain tests run in a state set by conditions" in
  [[App - RF board import]].

## History
| date | decision | replaced because | who |
|---|---|---|---|
