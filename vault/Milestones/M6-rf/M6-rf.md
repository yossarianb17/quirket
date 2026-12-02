---
milestone: M6-rf
phase: RF bridge (old phase 3)
status: in progress (stage A, B1, B2 gates passed)
release_of_record: none yet
---
# M6-rf

> Summary layer, 3.5 KB max.

## Goal
Microwave on the same nets as everything else: S-parameter blocks from Touchstone files,
transmission lines (ideal, lossy, microstrip), AC and S-parameter analysis, then RF as a
complex envelope on the same timeline as the digital and analog parts.

## Requirements (Sam's words, dated)
- 2026-12-01: "could do digital or analogue or microwave circuits with the right modeling."
- 2026-12-01: "let's get a thread moving on microwave too"
- 2026-12-01: "yes im interested in those capabilities" (Eb/N0 and BER for comms boards)
- 2026-12-01: "lets get option A going" (RF as a complex envelope on the shared timeline)
- 2026-12-01: "id like my version of quirket to be pointed at the band selector board showing how it selectively filters the signal for all 4 bands"

## Stages and gates (proposed, confirmed: no)
| Stage | Scope | Gate (reference, tolerance) | Status |
|---|---|---|---|
| A | Network algebra, Touchstone, `Circuit.ac` / `sparams`, ideal / RLGC / microstrip lines | scikit-rf, ngspice .ac, closed forms, Pozar Ex. 3.7; tolerances in [[Run 20261201-m6a-checks]] | pass |
| B1 | Circuit envelope, quasi-static: RF nets re-solved at the carrier as switch / bias states change; snapshots at a time | demodulated ngspice transient (steady state) and stage A AC; tolerances in [[Run 20261201-m6b1-checks-2]] | pass |
| B2 | Viewer RF mode (envelope traces, snapshot plots at the cursor) | page vs saved result (B5 in [[Run 20261201-m6b2-checks]]; with several carriers, B5 and B6 in [[Run 20261201-m6b3-checks]]) | pass |
| B3 | Envelope dynamics (group delay of filters and lines) | demodulated ngspice transient through the step | not started |
| C | Nonlinear RF blocks (amplifier P1dB / IP3, mixer) on the shared timeline | datasheet curves of a named part | not started |
| D | Microstrip from `.kicad_pcb` geometry (with M5) | field-solver or measured line | not started |
| E1 | BER vs Eb/N0 through linear paths (S21), noise from NF, BPSK / QPSK | theory curves and Monte Carlo, [[Run 20261201-m6e1-checks]] | pass |
| E2 | Compression, phase noise, real sync loops | after C | not started |

Plan and order: [[RF - stage plan]].

## Design today
- Conventions, Touchstone coverage: [[RF - network core]]
- Small-signal at the DC bias, port Norton drive, AC-only blocks: [[RF - AC and S-parameter analysis]]
- RF pins and domain, envelope solve after the transient, switch and amp blocks, several carriers: [[RF - envelope]]
- BER through a path, noise from NF, baseband rows: [[RF - comms]]
- Viewer: RF power rows, snapshot pane at the cursor, board lit by RF power: [[RF - viewer mode]]
- Line formulas and the choices between published variants: [[RF - line models]]
- Found on the way: Newton stopped while a diode was still limited ([[Core - solver]],
  [[Newton must not converge while a junction is limited]])

## Open items
- [ ] Bias tees (DC feed onto RF nets); RF power drawn back into the transient
- [ ] Full time-domain S-parameters (vector fitting, convolution) for signal integrity: later stage
- [ ] Complex reference impedances (only if a part needs them)
- [ ] Coupled microstrip, CPW, stripline, discontinuities (bends, tees, steps)

## Links
- Runs: [[Run 20261201-m6a-checks]], [[Run 20261201-m6b1-checks-2]], [[Run 20261201-m6b2-checks]], [[Run 20261201-m6b3-checks]]
- Lessons applied: [[ngspice T line needs a small max step]] (AC has no step; noted for B)
