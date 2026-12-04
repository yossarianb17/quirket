# Decisions: PDN / impedance

## 2026-12-04: PDN impedance from the small-signal solve, checked against a target

- **What:** `quirket.pdn.impedance(circuit, rail, freqs, target=...)`: 1 A small-signal
  injection at the rail at the DC operating point (regulators linearised, decaps with their
  ESR and ESL); `PDNReport` gives |Z|, the bands above target (`bands_over`) and the
  anti-resonance peaks (`peaks`). `target_impedance(v, ripple, i_step)` for the flat target.
- **Why:** Gap 5 of [[M8-mixed-signal]] (first part): an FPGA and ADC board fails on rail
  impedance before it fails on DC drop; the AC engine already holds every part, so the check
  is general and board-agnostic.
- **Evidence:** `tests/test_pdn.py`: a VRM and three-decap bank against the closed form
  (1e-6) and ngspice 42 AC (1e-4), 100 Hz to 1 GHz; bands and peaks against the closed form.
- **Not yet:** plane spreading inductance and cavity resonance from the layout (the plane
  solver is DC only), a load-current spectrum, regulator loop models beyond each block.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
