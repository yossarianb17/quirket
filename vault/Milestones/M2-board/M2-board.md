---
milestone: M2-board
phase: 2
status: gate passed
release_of_record: none yet
---
# M2-board

> Summary layer, 3.5 KB max.

## Goal
Simulate the whole rs422_uart rev C board: event-driven digital, an ATmega2560 USART model,
all eight channels, the board imported from its KiCad netlist, and the 5 V supply current.

## Requirements (Sam's words, dated)
- 2026-12-01: "Go. I'm going to bed, keep turning and accept assumptions." (the coordinator's
  plan put Phase 2 after a passing Phase 1).
- Gate from the scope doc: every part maps to a block or is flagged; simulated 5 V draw with
  all 8 TX pairs terminated compared with the design review's ~300 mA.

## Targets and gate
| Target | Reference | Tolerance | Status |
|---|---|---|---|
| Every part maps or is flagged | import report | none unmapped | pass on the RECONSTRUCTED netlist ([[Run 20261201-m2-gate]]) |
| 8 channels both ways | sent bytes | 0 bit / framing errors | pass |
| 5 V draw | design review ~300 mA | +/-20 % | pass (rerun on the real export) |

## Design today
- Import: `quirket.io.kicad` ([[Import - rev C netlist]]). The netlist is RECONSTRUCTED from
  design facts, not the real rev C export.
- MCU: [[ATmega2560]] behavioral model ([[Parts - ATmega2560]]).
- Board + far-end fixtures: `quirket.boards.rs422_revc`; gate `validation/m2_gate.py`
  ([[Validation - M2 gate]]).

## Open items
- [x] Sam: the real rev C project; rerun as [[Run 20261201-revc-gate]] (a Mega shield: MCU on the Mega)
- [x] How rev C gets 8 channels: Serial1-3 + SoftwareSerial on D30-D38 / A8-A12 (board README)
- [ ] Verify ATmega2560 ICC and TQFP pin numbers against the datasheet PDF (host blocked here)
- [x] Source of the ~300 mA: rev C design review finding 2, all 8 TX pairs terminated

## Links
- Design tree: [[Design tree (M2)]]
- Lessons: [[Threaded BLAS stalls small solves]]
