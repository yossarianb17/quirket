---
milestone: M7-app
topic: gaps found importing and testing an outside KiCad 5 board
confirmed: no
---
# App - outside board trial

Sam asked (2026-12-03): "find an interesting board which is modeled in kicad. find a
description of what the board does. import the board to quirket, model the components, and
perform a test to verify claims about the boards functionality." The board was a published
MIT-licensed KiCad 5 RF filter; its files and results stay in the project files, not here.
Each gap below was fixed in Quirket, with a test, rather than worked around.

## 2026-12-03: KiCad 4 and 5 PCB files read like current ones

- **What:** `read_pcb` takes `module` as well as `footprint`, and legacy arcs (`start` = centre,
  `end` = first point, `angle` = sweep) as start, mid and end. A footprint whose reference is
  still pcbnew's `REF**` is board-only, like KiCad 6's `board_only` attribute.
- **Why:** the board's PCB read as zero footprints, so `quirket check` listed every part as
  missing; its GND mounting holes showed up as schematic mismatches.
- **Limits:** the sweep direction of legacy arcs (clockwise on the page) is from KiCad's file
  format notes, not checked against a KiCad 5 install. It changes the drawn side of an arc, not
  its length.
- **Evidence:** `tests/test_open_board_gaps.py::test_a_kicad5_pcb_reads_its_modules_and_legacy_arcs`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: a part's pin names a net (`J1.1`) wherever a net is asked for

- **What:** `Project.port_node`, test-bench drives (board and system benches) and a user test's
  `board.v`, `board.sparams`, `board.gain_db` and `board.rf` take `REF.PIN` for the net on that
  pin, at the pin's own node where copper is modelled. A real net of that name wins.
- **Why:** an unlabelled board's nets are `Net-(C1-Pad2)`; a test had to know KiCad's
  auto-names to reach its own connectors.
- **Evidence:** `tests/test_open_board_gaps.py::test_a_part_pin_names_an_unnamed_net`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: `quirket test` runs a project's own test from the command line

- **What:** `quirket test PROJECT [TEST] [--set NAME=VALUE] [--bench B] [-o OUT]`: the app's
  run of a `tests/` function, printed; exit 1 when a check fails. No TEST lists them. Without
  `-o` the run is saved in the project's `runs/` like an app run, so the app lists and shows it.
  `quirket import PROJECT` now reports the project's own mapping (its `[blocks]`, `[params]`).
- **Why:** user tests ran only inside the app; CI and scripts had no way in. Sam, on a run made
  from the command line: "we have to run the test again to see it in the app?" The import report
  showed default rules while runs used the project's `[blocks]`, so the two disagreed.
- **Evidence:** `tests/test_open_board_gaps.py::test_the_command_line_runs_a_projects_test`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: ngspice is an S-parameter reference for Verify S-parameters

- **What:** `verify_sparams` takes `reference = ngspice` with `f_start`, `f_stop`, `points`,
  `sweep` (lin, dec): `quirket.io.ngspice.sparams` runs `.ac` on the circuit's SPICE netlist,
  each port driven in turn behind z0 (`rshunt = 1e12` gives series-capacitor nodes a DC path).
- **Why:** a frequency-domain board could be checked against a Touchstone file only; the
  engineering rule asks for ngspice where it applies.
- **Evidence:** `test_verify_sparams_against_ngspice` (1e-3 dB). On the trial board Quirket and
  ngspice agreed within 1e-9 dB from 0.1 to 150 MHz.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: parts' own parasitics, and coils described by their winding

- **What:** `Capacitor(esl, esr)`, `Inductor(rs, cp, rp)` (0 leaves each out); library parts
  `AirCoil` and `ToroidCoil` (`quirket.parts.coils`). Model note: [[Wound coils]].
- **Why:** the board's coils are given as winding notes (turns, core, wire), not values to
  trust; real coils have loss and self-resonance.
- **Evidence:** `test_lossy_parts_and_coils_match_ngspice` (1e-6 relative), skin-effect limits,
  Wheeler's formula (1 %).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## Open (found, not fixed)
- A trace on a layer whose ground is a same-layer pour (no plane below) is modelled as R only,
  no inductance; at 50 MHz and up a few cm of trace matters. Needs a model choice.
- S-parameters taken under a bench with `rf` / `load` drives include those terminations in
  parallel with the ports (S21 6 dB low through a 50 ohm pair). Run without the bench, or decide
  whether ports should replace a bench's drives on the same net.
- A bench sets parameters but not a part's block, so "as designed" (ideal) and "as built"
  (wound coils) took two projects sharing one KiCad folder.

## History
| date | decision | replaced because | who |
|---|---|---|---|
