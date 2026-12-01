---
milestone: M6-rf
phase: RF bridge (old phase 3)
status: in progress (stage A gate passed)
release_of_record: none yet
---
# M6-rf

> Summary layer, 3.5 KB max.

## Goal
Microwave on the same nets as everything else: S-parameter blocks from Touchstone files,
transmission lines (ideal, lossy, microstrip), AC and S-parameter analysis, then the same
blocks in transient next to the digital and analog parts.

## Requirements (Sam's words, dated)
- 2026-12-01: "could do digital or analogue or microwave circuits with the right modeling."
- 2026-12-01: "let's get a thread moving on microwave too"

## Stages and gates (proposed, confirmed: no)
| Stage | Scope | Gate (reference, tolerance) | Status |
|---|---|---|---|
| A | Network algebra, Touchstone, `Circuit.ac` / `sparams`, ideal / RLGC / microstrip lines | scikit-rf, ngspice .ac, closed forms, Pozar Ex. 3.7; tolerances in [[Run 20261201-m6a-checks]] | pass |
| B | SParams and lossy lines in transient (vector fit, passivity, convolution) | step response vs IFFT of the same S; ngspice lossy line; 1 % / 10 ps | not started |
| C | Nonlinear RF blocks (amplifier P1dB / IP3, mixer) on the shared timeline | datasheet curves of a named part | not started |
| D | Microstrip from `.kicad_pcb` geometry (with M5) | field-solver or measured line | not started |

Plan and order: [[RF - stage plan]].

## Design today
- Conventions, Touchstone coverage: [[RF - network core]]
- Small-signal at the DC bias, port Norton drive, AC-only blocks: [[RF - AC and S-parameter analysis]]
- Line formulas and the choices between published variants: [[RF - line models]]
- Found on the way: Newton stopped while a diode was still limited ([[Core - solver]],
  [[Newton must not converge while a junction is limited]])

## Open items
- [ ] Sam: a real RF part or board to aim stage B/C at (amplifier .s2p, filter, a layout)
- [ ] Sam: confirm stage order (B transient before C nonlinear)
- [ ] Complex reference impedances (only if a part needs them)
- [ ] Coupled microstrip, CPW, stripline, discontinuities (bends, tees, steps)

## Links
- Run: [[Run 20261201-m6a-checks]]
- Lessons applied: [[ngspice T line needs a small max step]] (AC has no step; noted for B)
