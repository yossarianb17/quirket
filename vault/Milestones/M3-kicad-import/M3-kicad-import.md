---
milestone: M3-kicad-import
phase: 3
status: gate passed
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
| Real rev C project imports | import report | no unflagged parts, no board Python | pass ([[Run 20261201-revc-gate]]) |
| M2 gate on the real export | M2 gate | passes; diff vs reconstruction reported | pass, 273.0 mA vs ~300 mA; it is a Mega shield ([[Run 20261201-revc-gate-2]]) |
| Schematic vs PCB cross-check | `.kicad_pcb` nets | clean on rev C; catches a renamed net | pass on rev C; catches rename and short on a demo |
| Parser robustness | 3+ open KiCad projects | no crash; unmapped parts flagged | pass, KiCad demos |
| PCB reader geometry | KiCad Gerber X2 pad flashes | 0.001 mm, same net | pass, 13 demo boards + rev C fab Gerbers |
| Pair lengths | rev C `pair_skew.txt` | 0.01 mm | pass, 16 pairs |

Plan: [[Roadmap - priorities after M2]] and the plan doc
(https://claude.ai/artifact/TdWW9EoimythpyouapYYUC).

## Design today
- `read_project()` takes `.kicad_pro` / `.kicad_sch` (via kicad-cli) or `.net`; parts map
  through `quirket.library.default_rules` ([[Import - mapping rules]]); rev C uses them.
- `.kicad_pcb` reader and schematic-to-board cross-check ([[PCB reader]]).
- `quirket.toml` + `.qres` results + `quirket import|check|run`
  ([[Project file, results file and CLI]]); rev C setup in `boards/rs422_uart_revC/`.
- Rev C: AM26C31 enables modelled (DE = D40 + R9; DE low gives high-Z drivers); pins and
  values cite datasheets ([[Rev C setup]], [[Run 20261201-revc-gate-2]]).
- Gate checks without rev C: `validation/m3_gate.py` ([[Run 20261201-m3-checks]]).

## Open items
- [x] Sam: rev C KiCad project (uploaded 2026-12-01; in `boards/rs422_uart_revC/kicad/`)
- [ ] Sam: review the rev C setup assumptions ([[Rev C setup]])
- [ ] Sam: KiCad version and how board repositories run CI
- [x] Sam: board view source: PCB file, Gerber X2 later
