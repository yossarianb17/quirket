---
milestone: M7-app
phase: 7 (front-facing app)
status: in progress
release_of_record: none yet
---
# M7-app

> Summary layer, 3.5 KB max. Detail: [[App - plan]].

## Goal
Quirket as a general app anyone can use: drop board files in, fill every part with a block,
see the system as blocks inside blocks, run tests, read the results. Boards are examples
that drive new tools and grow the block library.

## Requirements (Sam's words, dated)
- 2026-12-01: "it should have a front facing application that let's a human appreciate the tests being performed"
- 2026-12-01: "the app is the goal ... the boards we are analyzing are just examples so we can make more tools"
- 2026-12-01: "we should design this to be used by anyone" / "we should assume this app won't have AI integration"
- 2026-12-01: "the user would likely import boards one at a time and then connect manually"
- 2026-12-01: "we should have built in code editor to look at the blocks"
- 2026-12-01: "the blocks are organized roughly how the are on the board" with an option "organized by block type"
- 2026-12-01: "get working through all these" (stages A to E)
- 2026-12-02: "the tolerance is ok" (stage A voltage check A2b, 1e-5 V)
- 2026-12-02: "run those suggestions. also take a pass from a UX perspective" (cancel, edit settings, undo)
- 2026-12-02: picked "Finish the plan (Parts, Results)" as the next stage (stage G below)
- 2026-12-02: "lets queue all these tasks" (layout views, stage H); accepted H2b / H3b

## Stages and gates (proposed, confirmed: no)
| Stage | Scope | Gate (reference, tolerance) | Status |
|---|---|---|---|
| A | Systems: `[[board]]` / `[[link]]`, hierarchy in runs | rev C as 9 boards = fixture run; A2b 1e-5 V (Sam) | [[Run 20261202-m7a-checks]] |
| B, C | Shell, code editor; system view, connect by hand | parts show the mapping rule; nets, links drawn once | `tests/test_app.py` |
| D | Tests, run library, viewer | app run = CLI run | [[Run 20261202-m7d-checks]] |
| E | Verification tests (block or board vs a reference file), compare runs | M1 channel through the app's Verify reproduces the M1 gate (see [[App - verification]]) | [[Run 20261202-m7e-checks]] |
| F | Settings, raw TOML, undo, cancel, UX pass | app run = CLI run with the progress hook | [[Run 20261202-m7d-recheck]] |
| G | Part models, BER test, run report | see [[App - parts and results]] | [[Run 20261202-m7g-checks]] |
| H | Layout views: trace map, routes, plane drop, copper on/off | H1-H4; H2, H3 failed as written, H2b/H3b (Sam) | [[Run 20261202-m7h-checks2]] |
| I | [[App - components]], [[App - RF board import]], [[App - test benches]] | tests | pytest |

## Design today
- Workflow, answers, technology: [[App - plan]]
- Systems of boards, links, hierarchy in runs: [[App - system]]
- Stage A gate (A2 failed as written; A2b accepted by Sam): [[App - stage A gate]]
- App page, actions, files it writes: [[App - shell]]
- Tests, run folders and manifests, results: [[App - tests and results]]
- Verify (ngspice, CSV, Touchstone) and Compare: [[App - verification]]
- Settings forms, raw TOML, undo, cancel, UX pass: [[App - editing and UX]]
- Part models in [blocks], BER test, run report: [[App - parts and results]]
- Copper views: [[App - layout views]]; project code: [[App - project code and trust]]

## Open items
- [x] Sam accepted A2b (1e-5 V) as the stage A voltage check (2026-12-02)
- [ ] Library validation stays in the development workflow, not the app (Sam)
- [x] Sam accepted H2b / H3b in place of H2 / H3 (2026-12-02)

## Links
- Plan doc: https://claude.ai/artifact/Mr6XWm32aXzXbM3mj8ZWh7
