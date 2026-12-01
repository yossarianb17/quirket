# Decisions: RF / network core

## 2026-12-01: Network with real per-port references; Touchstone v1/v2 read, v1 write

- **What:** `quirket.rf.Network` holds S over frequency with one real, positive reference
  impedance per port (power waves; equal to pseudo-waves for real references). S, Z, Y and
  ABCD conversions; renormalisation by `S' = K (S - G)(I - G S)^-1 K^-1`, which stays finite
  where Z or Y is singular (shorts, opens, lossless resonances); cascade through ABCD; linear
  interpolation of real and imaginary parts, no extrapolation. Touchstone: read v1 and v2
  (S/Y/Z, RI/MA/DB, any unit, 21_12 and 12_21 order, Full/Lower/Upper, per-port
  [Reference], two-port noise kept raw); write v1, or v2 when references differ. G and H
  parameters are refused.
- **Why:** Real references cover vendor files and every bench Sam has named. Complex
  references add a choice of wave definition that no part needs yet. scikit-rf stays an
  optional reference, not a dependency, so the core runs on numpy alone.
- **Evidence:** [[Run 20261201-m6a-checks]] A1, A2, A8; `src/quirket/rf/network.py`,
  `src/quirket/rf/touchstone.py`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
