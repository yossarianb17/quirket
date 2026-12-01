---
milestone: M3-kicad-import
phase: 3
status: in progress
release_of_record: none yet
---
# M3-kicad-import

> Summary layer, 3.5 KB max.

## Goal
Point Quirket at a KiCad project and get a simulation with no board-specific Python: parts
mapped from schematic fields, the PCB file read as well, and a command line and CI job that fit
a board development toolchain.

## Requirements (Sam's words, dated)
- 2026-12-01: "let's merge this and look toward next steps. I'd like to prioritize import from
  kicad to get this integrated into board development toolchains."

## Targets and gate (proposed, confirmed: no)
| Target | Reference | Tolerance | Status |
|---|---|---|---|
| Real rev C project imports | import report | no unflagged parts, no board Python | waiting on the rev C project |
| M2 gate on the real export | M2 gate | passes; diff vs reconstruction reported | waiting on the rev C project |
| Schematic vs PCB cross-check | `.kicad_pcb` nets | clean on rev C; catches a renamed net | not started |
| Parser robustness | 3+ open KiCad projects | no crash; unmapped parts flagged | not started |

Plan: [[Roadmap - priorities after M2]] and the plan doc
(https://claude.ai/artifact/TdWW9EoimythpyouapYYUC).

## Design today
- `quirket.io.kicad` reads exported `.net` files; mapping is the per-board `revc_rules` list.

## Open items
- [ ] Sam: rev C KiCad project (schematic + PCB) into `boards/rs422_uart_revC/`
- [ ] Sam: KiCad version and how board repositories run CI
- [ ] Sam: board view source, PCB file (proposed) or Gerbers
