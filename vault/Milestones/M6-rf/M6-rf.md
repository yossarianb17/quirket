---
milestone: M6-rf
phase: RF bridge (old phase 3)
status: in progress (stage A, B1-B3, C1, D1, E1, E2 gates passed)
release_of_record: none yet
---
# M6-rf

> Summary layer, 3.5 KB max.

## Goal
Microwave on the same nets as everything else: S-parameter blocks, lines, AC and S-parameter
analysis, RF as a complex envelope on the shared timeline, comms figures of merit.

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
| B1 | Circuit envelope, quasi-static (RF re-solved as switch / bias states change); snapshots | demodulated ngspice transient (steady state) and stage A AC; tolerances in [[Run 20261201-m6b1-checks-2]] | pass |
| B2 | Viewer RF mode (envelope traces, snapshots at the cursor) | page vs saved result, [[Run 20261201-m6b2-checks]], [[Run 20261201-m6b3-checks]] | pass |
| B3 | Envelope dynamics (`rf.dynamic`, fitted blocks) | ngspice transients, [[Run 20261202-m6b3-dynamics-2]] | pass |
| C1 | Memoryless nonlinear blocks (compression, limiter), BER chain with interferers | ngspice two-tone, datasheet points, Monte Carlo; [[Run 20261202-m6c1-checks-2]] | pass |
| D1 | RF nets as solved, dispersive lines (`[rf] board_lines`) | openEMS, [[Run 20261202-m6d-lines]] | pass |
| E1 | BER vs Eb/N0 through linear paths (S21), noise from NF, BPSK / QPSK | theory curves and Monte Carlo, [[Run 20261201-m6e1-checks]] | pass |
| E2 | LO phase noise, Gardner and carrier loops | closed forms, [[Run 20261202-m6e2-sync]] | pass |

Plan and order: [[RF - stage plan]].

## Design today
- Conventions, Touchstone coverage: [[RF - network core]]
- Small-signal at the DC bias, port Norton drive, AC-only blocks: [[RF - AC and S-parameter analysis]]
- RF pins and domain, envelope solve after the transient, switch and amp blocks, several carriers: [[RF - envelope]]
- Harmonic balance and the device-level envelope (both ways, transistor circuits): [[RF - harmonic balance]]
- BER through a path, noise from NF, baseband rows: [[RF - comms]]
- Compression, limiter, chain with interferers: [[RF - nonlinear]]
- Phase noise mask, tracking loops, slips: [[RF - sync]]
- Board RF nets as lines: [[RF - board lines]]
- Viewer: RF power rows, snapshot pane at the cursor, board lit by RF power: [[RF - viewer mode]]
- Line formulas and the choices between published variants: [[RF - line models]]
- Found on the way: [[Newton must not converge while a junction is limited]]

## Open items
- [ ] Bias tees (DC feed onto RF nets); RF power drawn back into the transient (device-level
  circuits: done by [[RF - harmonic balance]]; RF blocks still one way)
- [ ] Time-domain S-parameters for signal integrity (B3 fits are per carrier)
- [ ] Complex reference impedances (only if a part needs them)
- [ ] D2: bends, steps, tees; dispersion and loss gates (thick substrate); coupled RF lines
- [ ] Mixers; amplifier memory (bias, thermal); limiter recovery time

## Links
- Runs: linked from the stage table.
- Lessons applied: [[ngspice T line needs a small max step]]
