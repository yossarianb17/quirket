---
milestone: M0-setup
phase: 0
status: gate passed
release_of_record: none yet
---
# M0-setup

> Summary layer, 3.5 KB max.

## Goal
Repo and vault in place, tool survey re-checked, first decision recorded, and a pin API
sketch Sam signs off before any solver code is written.

## Requirements (Sam's words, dated)
- 2026-12-01: "every IC could be defined by a block of python with inputs and outputs on the
  pin, the circuitry in between could be modeled with a discrete time step. could do digital or
  analogue or microwave circuits with the right modeling."
- 2026-12-01: repo "quirket ... private under me"; solver option B: "lets do it".

## Targets and gate
| Target | Reference | Status |
|---|---|---|
| Repo + vault skeleton | Scope doc layout | done |
| Tool table re-checked | Current releases | done, [[Existing tools (2026-12)]] |
| Solver core decision | Scope doc options A to D | done, Sam chose B, [[Core - solver]] |
| Pin API sketch | Sam's review | done, Sam signed off, [[Pin API]] |

Gate: Sam signs off the API sketch and the solver decision. **Passed 2026-12-01.**

## Design today
- Solver: own MNA, implicit (trapezoidal / Gear-2), Newton, variable step with breakpoints.
- Pin API: v0.1 adopted ([[Pin API sketch]]).

## Open items
- [x] Sam reviews [[Pin API sketch]]: signed off 2026-12-01
- [ ] M1 test cases: cable length, gauge, baud rates
- [ ] Bench measurements from the built rev C board?
- [ ] Speed target for a board-level run
- [ ] Priority after M1: RF bridge or digital + KiCad import
- [ ] Propose the three vault skills (start-sim-milestone, record-sim-decision, add-validation-run)
- [ ] Antenna vault `_templates/` live on another machine (C:\sims\Design-Library); fields here
      were adapted from the skills' text. Compare when convenient.

## Links
- Design tree: [[Design tree (M0)]]
- Scope doc: https://claude.ai/artifact/8LnsaTsQhJNTqCQaPp7thB
- Lessons applied: none yet (vault is new)
