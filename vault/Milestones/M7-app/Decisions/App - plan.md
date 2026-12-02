# Decisions: App / plan

## 2026-12-01: a general app built around import, parts, system, tests, results

- **What:**
  - Five steps, one tab each: Import (KiCad project, netlist, PCB, Touchstone), Parts (every
    part filled from the block library or flagged; a flagged part takes an imported block file,
    a template generated from its pins, a library part, S-parameters, or is skipped), System
    (blocks inside blocks: system, boards, parts, sub-blocks, code), Tests, Results (the
    current viewer's tabs plus run library, comms / BER, report, compare).
  - No AI features in the app; Claude works on the same plain files (`quirket.toml`,
    `blocks/*.py`, run folders) as any editor.
  - Boards are joined by hand: import one board at a time; each board is a block whose
    connectors are ports; the user links two ports, checks a pin map (paired by number by
    default) and picks what sits between (mated, a cable block, an S-parameter file). Links
    are saved as `[[link]]` in the project file.
  - Board-level layout: blocks placed roughly where the parts are on the PCB by default; an
    Arrange switch also groups them by block type, or uses schematic positions.
  - A built-in code editor (CodeMirror 6 bundled into the repo, no CDN) shows and edits blocks;
    most block code will be imported.
  - Library validation stays in the development workflow; the app offers verification tests
    (compare a block or board with a reference file at a tolerance).
  - Technology: grow the stdlib server + plain JavaScript viewer; no framework.
- **Why:** Sam's review of the scoping plan and mockups (quotes in [[M7-app]]). The engine
  already imports and maps parts (M3); the app makes that visible.
- **Evidence:** plan doc https://claude.ai/artifact/Mr6XWm32aXzXbM3mj8ZWh7; mockup generated
  from rev C in project files (quirket/app_scoping/).
- **Who decided:** Sam ("we should design this to be used by anyone", "the user would likely
  import boards one at a time and then connect manually", "we should have built in code
  editor", "this type of validation is not build into the app", "organized roughly how the
  are on the board ... or organized by block type", "get working through all these").
  Stage split and technology: Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
