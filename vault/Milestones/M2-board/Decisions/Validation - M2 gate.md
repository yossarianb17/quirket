# Decisions: validation / M2 gate

## 2026-12-01: Far-end fixtures, traffic window, +/-20 % on 300 mA

- **What:** Each channel connector gets a far board: 10 m lossless cable from our TX pair to a
  120 ohm + 1 k terminated AM26C32 and UART decoder, and a far AM26C31 + UART source driving a
  second cable into our RX pair. The far side has its own 5 V source, so `V5` is only this
  board. Supply is averaged over the traffic window (all 8 channels sending both ways, 4
  PRBS-7 bytes each) and reported idle too. Pass: within +/-20 % of 300 mA.
- **Why:** "All 8 TX pairs terminated" means a far-end 120 ohm on each TX pair; the estimate
  is approximate, so a tolerance band was stated before the run.
- **Evidence:** `validation/m2_gate.py`.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
