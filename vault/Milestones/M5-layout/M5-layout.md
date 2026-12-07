---
milestone: M5-layout
phase: 5
status: in progress (stage C gate passed)
release_of_record: none yet
---
# M5-layout

> Summary layer, 3.5 KB max.

## Goal
Layout-aware simulation: the copper in `.kicad_pcb` becomes circuit elements between the pins
of each net (trace R, L, C, delay, vias, coupling, plane resistance), so a run sees the board
instead of ideal wires, for any KiCad board and stackup (rev C is the validation example).
Off by default; existing runs and gates do not change.

## Requirements (Sam's words, dated)
- 2026-12-01: "yeah lets look at M5"
- 2026-12-01: first target, chosen on the decision card: "Rev C RS422 first"
- 2026-12-02: "the app is the goal ... the boards we are analyzing are just examples"

## Stages and gate (proposed, confirmed: no)
| Stage | Scope | Gate (reference, tolerance) | Status |
|---|---|---|---|
| A | `quirket.layout`: per-net graph, routed lengths | G1: DRC 0 unconnected; `build/pair_skew.txt`, 0.01 mm | pass ([[Run 20261201-m5a-checks]]) |
| B | Cross-sections: Z0, delay, L, C per metre for any stackup; DC R per metre | G2: Cohn stripline 0.5 %, M6 microstrip 1 %, openEMS ([[Validation - field reference]]) Z0 2 % / delay 1 % | pass ([[Run 20261202-m5b-checks]]) |
| C | Pins split per net, lumped RLC cells, `[layout]` option, power-net resistance (plane grid reduced to pins), rev C report | G5: ngspice on the same extracted netlist, 1 % / 50 ps, and exact lines 2 %; G3: plane R vs rho L/(wt) and mesh convergence, 1 % | pass ([[Run 20261202-m5c-checks]]) |
| D | Coupled inductors, coupled cross-sections and extraction, via R/L and field-solved pad C ([[Layout - via capacitance]]), return-path findings ([[Layout - stage D plan]]) | G7a ngspice 1 %; G7b exact coupled lines 2 %; G4a Cohn coupled 1 %; G4b openEMS pair 3 %; G4c via C vs openEMS 20 % (via L not gated); G6 measured 5 V (if a board exists) | pass except G6 open ([[Run 20261202-m5d-checks]]) |
| E | Stackup source ([[Layout - stackup source]]), conformal mask and etch ([[Layout - mask and etch]]) | openEMS 7 cases 3 % | pass (`tests/test_mask_etch.py`) |

Plan: [[Layout - plan and first target]].

## Design today
Per-net copper graph (vias in pads join their pads; tracks join the pads and vias they cross): [[Layout - net graph]], shown in the viewer's Layout tab
([[Viewer - layout tab]]); cross-sections [[Layout - cross-sections]]. In the circuit when asked (`[layout]` or
`quirket run --layout`): signal traces as lumped cells ([[Layout - traces in the netlist]]),
power nets as resistance between pins ([[Layout - power nets]]); with `coupling = true`, side-by-side traces as coupled cells, and with `vias = true`, vias as barrel R and L plus field-solved pad capacitance ([[Layout - via capacitance]]); return-path findings in the report. Stackup from the board, KiCad's default (warned) or a project file; optional conformal mask and etch.

## Split with M6 stage D (Sam approved 2026-12-02)
M5 owns geometry (`Stackup`, per-net `Segment` records), non-RF cross-sections and the
transient circuit. M6-D uses the segments for RF networks, dispersion and discontinuities,
gated on the SP4T and LNA boards (results outside the public repo). M5 does not edit M6 files.

## Open items
- [x] Sam: approve the M5 / M6-D split (2026-12-02, [[RF - stage plan]])
- [ ] Sam: a built rev C and a meter, for G6?
- [x] Sam: field reference is openEMS (2026-12-02)
- [ ] Sam: can the rev C EM results in the SP4T note be M6-D's reference?

## Links
- Lessons applied: none yet
