---
milestone: M1-RS422-channel
phase: 1
status: in progress
release_of_record: none yet
---
# M1-RS422-channel

> Summary layer, 3.5 KB max.

## Goal
Simulate one channel of the rs422_uart rev C board end to end: UART bit stream into an
AM26C31 driver, twisted-pair cable, 120 ohm termination with 1 k idle bias, AM26C32 receiver at
5 V, UART decoder out. Produce waveforms, an eye diagram and a bit check.

## Requirements (Sam's words, dated)
- 2026-12-01: first prototype is one channel of the RS422/UART board (from the scope doc,
  proposed by Claude; the board choice is confirmed: no).
- 2026-12-01: test cases 10 m and 100 m at 115.2 kbit/s and 1 Mbit/s: "Go".
- 2026-12-01: "keep turning and accept assumptions" (assumptions recorded as confirmed: no).

## Targets and gate
| Target | Reference | Tolerance | Status |
|---|---|---|---|
| Same netlist (driver/receiver as SPICE macromodels) | ngspice 42 via InSpice | 1 % voltage, 50 ps edge time | see latest run in Runs/ |
| Open cable idles receiver high through 1 k bias | Expected behavior | RXD = 1, VID >= 200 mV | see latest run |
| Removing the 120 ohm shows reflections | Expected behavior | overshoot >= 10 % off, <= 5 % on | see latest run |
| Long cable at high baud closes the eye | Expected behavior | height falls; 1000 m 10 Mbit/s closed | see latest run |

Method: [[Validation - gate method]].

## Design today
- Engine: own MNA, trapezoidal, LTE step control, breakpoints on every edge and digital event
  (`src/quirket/core/`). Digital kernel with processes and `@Block.on` callbacks.
- Parts: [[AM26C31]], [[AM26C32]] ([[Parts - driver and receiver]]).
- Cable: lossless MoC and lossy sectioned model, 24 AWG assumption ([[Bridges - cable]],
  [[Test cases]]).
- Board: `quirket.boards.rs422.make_channel`; gate script `validation/m1_gate.py`.

## Open items
- [ ] Sam: confirm cable (gauge, make) or send its datasheet
- [ ] Bench scope traces from the built board (Sam)
- [ ] Check inferred datasheet columns against the PDFs (VOH, VOD, ICC rows)
- [ ] Receiver input capacitance (5 pF assumed)

## Links
- Design tree: [[Design tree (M1)]]
- Lessons applied/learned: [[Floating common mode stalls the step control]],
  [[ngspice T line needs a small max step]]
