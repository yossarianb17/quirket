---
## 2026-12-01: parts map from the schematic through one generic rule list, no board-specific Python

- **What:** `quirket.library.default_rules(params)` tries, in order: a `Quirket` field (library
  entry name, or `skip: <reason>`; `Quirket.<param>` fields set parameters); KiCad's
  `Sim.Enable` / `exclude_from_sim` (flag); KiCad `Sim.*` fields for R, C, L, DC V and I, and
  SPICE-typed R/C/L/V/I with a plain or `DC x` model; the part library by value or symbol name
  (`AM26C31*`, `AM26C32*`, `ATMEGA2560*`); built-in passives by symbol or reference prefix
  (lenient values: first word, decimal comma); flags for connectors, crystals and mechanical
  parts; finally "no model for <value> in the part library". A rule that raises becomes a flag
  naming the error. `params={"U1": {...}}` overrides per reference. `read_project()` takes a
  `.kicad_pro`, `.kicad_sch` (via `kicad-cli sch export netlist`) or `.net`.
- **Why:** M3 goal, "no board-specific Python". Sim fields first so boards already set up for
  KiCad's simulator map without extra work. A field on the symbol keeps the choice in the
  design files, where a designer edits it. Alternative considered: a mapping table file per
  board; rejected for now because it duplicates what symbol fields already hold.
- **Evidence:** rev C maps identically to the hand-written M2 rules
  (`tests/test_kicad_import.py::test_default_rules_match_revc_rules`) and the M2 gate passes
  with them; [[Run 20261201-m3-checks]] (19 KiCad demo projects, no silent part).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** per-board `revc_rules` as the way rev C maps (kept as a test reference)

## History
| date | decision | replaced because | who |
|---|---|---|---|
