---
milestone: M1-RS422-channel
phase: 1
status: not started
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
- Cable length, gauge and baud rates: **open**.

## Targets and gate
| Target | Reference | Tolerance | Status |
|---|---|---|---|
| Same netlist (driver/receiver as SPICE macromodels) | ngspice via InSpice | 1 % voltage, 50 ps edge time | not started |
| Open cable idles receiver high through 1 k bias | Expected behavior | Y = 1 | not started |
| Removing the 120 ohm shows reflections | Expected behavior | visible ringing | not started |
| Long cable at high baud closes the eye | Expected behavior | eye height falls | not started |

## Design today
none yet. Builds on the adopted pin API v0.1 ([[Pin API sketch]]).

## Open items
- [ ] Cable lengths, gauge, baud rates for the test cases (Sam)
- [ ] Bench scope traces from the built board? (Sam)
- [ ] Datasheet revisions for AM26C31 and AM26C32; model notes in Shared/Models/

## Links
- Design tree: [[Design tree (M1)]]
- Lessons applied: none yet
