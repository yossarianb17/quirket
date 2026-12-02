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

## Stages and gates (proposed, confirmed: no)
| Stage | Scope | Gate (reference, tolerance) | Status |
|---|---|---|---|
| A | Boards inside a system: `[[board]]` / `[[link]]` in quirket.toml, hierarchy saved with runs | rev C as 9 boards vs the fixture run: same bytes, voltages within 1e-9 V; A2 not met, Sam accepted A2b 1e-5 V ([[App - stage A gate]]) | done: [[Run 20261202-m7a-checks]] |
| B | App shell: Import, Parts, built-in code editor | each rev C part shows the mapping report's rule; fresh import flags the same parts | done: `tests/test_app.py` |
| C | System view: zoomable blocks, layout by board / type / schematic, connect boards by hand | each net drawn between exactly its parts; each link drawn once | done: `tests/test_app.py` |
| D | Tests and Results: test picker, run library, viewer tabs | app-started run equals the CLI run | done: [[Run 20261202-m7d-checks]] |
| E | Verification tests (block or board vs a reference file), compare runs | M1 channel through the app's Verify reproduces the M1 gate (rev C has no ngspice reference; see [[App - verification]]) | [[Run 20261202-m7e-checks]] |
| F | Settings, raw TOML, undo, cancel, UX pass | app run = CLI run with the progress hook | [[Run 20261202-m7d-recheck]] |
| G | Parts: library part, Touchstone or leave out; BER test; run report | see [[App - parts and results]] | [[Run 20261202-m7g-checks]] |

## Design today
- Workflow, answers, technology: [[App - plan]]
- Systems of boards, links, hierarchy in runs: [[App - system]]
- Stage A gate (A2 failed as written; A2b accepted by Sam): [[App - stage A gate]]
- App page, actions, files it writes: [[App - shell]]
- Tests, run folders and manifests, results: [[App - tests and results]]
- Verify (ngspice, CSV, Touchstone) and Compare: [[App - verification]]
- Settings forms, raw TOML, undo, cancel, UX pass: [[App - editing and UX]]
- Part models in [blocks], BER test, run report: [[App - parts and results]]

## Open items
- [x] Sam accepted A2b (1e-5 V) as the stage A voltage check (2026-12-02)
- [ ] Library validation stays in the development workflow, not the app (Sam)

## Links
- Plan doc: https://claude.ai/artifact/Mr6XWm32aXzXbM3mj8ZWh7
