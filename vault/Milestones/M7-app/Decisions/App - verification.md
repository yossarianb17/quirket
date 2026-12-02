---
milestone: M7-app
topic: verification and compare (stage E)
confirmed: no
---
# App - verification

## 2026-12-02: Verify against ngspice, a CSV or a Touchstone file; Compare two runs; gate on the M1 channel

- **What:** Three more tests on the app's Tests step, each a run folder like the others.
  - `verify`: runs the project, then compares nets with a reference: `ngspice` (the same
    netlist from `Circuit.spice`, M1's options, max step 1 ns; the netlist is kept as
    `reference.cir`) or a CSV (`time, net1, net2...`, header row). Metric: M1's tube error
    (largest |dV| with a +/- slide, default 50 ps) as a share of the reference peak-to-peak,
    default 1 %. Chart: run and reference overlaid.
  - `verify_sparams`: S-parameters between nets vs a Touchstone file at its frequencies,
    every Sij in dB within a tolerance (default 0.5 dB), magnitudes floored at -100 dB.
  - `compare`: two saved transient runs, the same nets: largest |dV| and tube error, overlay.
  - Engine: `[run]` may set solver options (`reltol`, `abstol_v`, `abstol_i`, `max_step`,
    `method`, `first_step`) for projects and systems. `quirket.boards.rs422.channel_board`
    puts the M1 channel in a system; `examples/m1_channel` is that system with M1's settings.
- **Why:** Sam: "we can use the app to conduct verifications" while library validation stays
  in the workflow. The stage E gate was written as "rev C channel 1 verification reproduces
  the M1 result"; rev C has no ngspice reference (its MCU and UART blocks are digital, with
  no SPICE form), so the gate is run on the M1 channel itself, which is what M1 measured.
- **Evidence:** [[Run 20261202-m7e-checks]]; `tests/test_app.py` (CSV self-check and 10 mV
  offset, run vs run, two cascaded 2-ports vs a file, ngspice when installed).
- **Who decided:** Claude, confirmed: no (gate moved from rev C to the M1 channel)
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
