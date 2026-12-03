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

## 2026-12-02: Frequency-domain tests read board states at times marked in the bench's run

- **What:**
  - S-parameter, Verify S-parameters and BER tests take `at`: times in the bench's transient
    (blank: its `settle`). The board runs once to the last time; at each time every stateful
    RF block takes the state it has then, and the test runs once per state (files
    `name_t1`, `name_t2`, ...; summary `states`, one per time, led by the first).
  - A block whose state a moment earlier (1 % of the time, at most 20 ns) differs is listed
    as `changing`; the app and the report flag it as a part-way state.
  - `at` without a bench is refused.
  - UX: in a transient run's waveforms, "Frequency-domain test at A" marks cursor A's time
    and the run's bench on the three frequency-domain tests and opens Tests. Results show
    one button per marked time; the report has one section per state.
- **Why:** Sam: "it the user could be able to click at a point in the timeline and say 'add
  frequency domain test here'". One bench can then walk a board through all its states.
- **Validation:** one bench steps the QPC6044's controls at 2 us; marked times give RF1's
  0.87 dB and RFC-RF1 isolation 66 dB with RF2 on (Rev. J, 0.01 dB), and the time 50 ns into
  the 150 ns switching time is flagged
  (`tests/test_app.py::test_one_bench_walks_through_states_marked_in_its_run`). The browser
  flow (transient, cursor, button, two-state result) was driven end to end with Playwright.
- **Who decided:** marked times: Sam ("that sounds like a reasonable functionality") and the
  timeline action (his words above). Format and flag rule: Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-03: Tests is a Test benches page; a bench keeps its own tests

- **What:**
  - A bench can hold the tests that run on it: `[[bench.NAME.test]]` with `type` (any app
    test that takes a bench) and that test's settings; `at` is a list of times. A test's
    settings are checked against the app's test list when the bench is loaded or saved.
  - Step 4 is "Test benches" (`src/quirket/viewer/static/bench.js`): a rail of benches, a
    "+ New bench" menu of outlines (Blank, Static levels, Digital link, UART, Board states
    for RF, Copy), "Other tests (one-off)" (the old test cards) and Run settings.
  - The open bench: name, doc, default, Duplicate, Delete, Save; settle and stop; a stimulus
    timeline of every drive up to the stop (dense clocks as a band, UART byte labels, the
    settle time, the `at` marks of its tests: drag to move, click to add, double-click to
    remove); a Form tab (one row per drive: net, kind DC/Step/PWL/Clock/Bits/UART, fields
    with SI units such as `10u` or `115.2k`, a sparkline) and a TOML tab (the bench's
    tables as the file has them, comments kept).
  - Right panel: tests on the bench with Run, Edit, Results and the last result
    (pass/fail/done); "+ Add a test"; "Run all on this bench" (one after another); checks
    before running (drives build, nets exist, marks after settle and before stop, ports).
  - The server checks and draws (`bench_preview`) but writes only on Save
    (`save_bench` replaces the bench's tables in place; `delete_bench`). Run saves first.
- **Why:** Sam: "this should really be a page for building and reviewing testbenches ...
  maybe we have a code editor to look at the testbench, a menu to generate new testbenches
  with outlines for the various testtypes with pre-selected fields, a visualizer for
  stimuli." He approved the mockups ("looks good, build the concept"). The mockup's
  "Power-up" outline is not built: it would drive supply nets the project already powers.
- **Evidence:** `tests/test_app.py::test_benches_with_their_tests_are_written_as_text`;
  the page driven with Playwright on a two-board system: outline, form and TOML, mark drag,
  save, add a transient test, run, last-result pill, Results link.
- **Who decided:** the page and its parts: Sam (words above). Outlines, layout details,
  `[[bench.NAME.test]]` format: Claude, confirmed: no.
- **Supersedes:** the Tests tab bench editor in "Every test runs the board under a test
  bench" (now in History).

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | Tests tab: test cards plus a bench editor card (drive rows as TOML text) | Sam asked for a page to build and review benches | Claude, confirmed: no |
