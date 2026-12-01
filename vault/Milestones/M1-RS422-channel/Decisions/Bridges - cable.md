# Decisions: bridges / cable

## 2026-12-01: Lossy cable = lossless sections + skin-effect ladders; no dielectric loss

- **What:** `TwistedPair(model="lossy")` cuts the line into one lossless MoC section per 5 m
  (at least 4). Before each section, the section's series loss sits in one leg (legs
  alternate): R_dc plus an R||L ladder fitted by NNLS to the skin-effect R(f) from 10 kHz to
  300 MHz. Inner section nodes leak 10 Mohm to GND to define common mode. Dielectric loss is
  off (`tan_d = 0`).
- **Why:** Lossless sections are exact for the delay at any step up to TD, so no LC-ladder
  ringing. A dielectric ladder fitted with tan d = 2e-4 adds under 0.05 dB per 100 m at
  10 MHz, and its near-floating 60 Mohm nodes made the run diverge; leaving it out costs
  nothing measurable at these rates. Revisit for RF-rate links.
- **Evidence:** `src/quirket/bridges/cable.py`; `tests/reference/test_ngspice_benches.py::test_cable`;
  lesson [[Floating common mode stalls the step control]].
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
