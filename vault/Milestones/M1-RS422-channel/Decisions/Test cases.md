# Decisions: test cases

## 2026-12-01: Gate cases are 10 m and 100 m of cable at 115.2 kbit/s and 1 Mbit/s

- **What:** The ngspice comparison runs these four cases, each with the lossless and the lossy
  cable model, 16 PRBS-7 bytes, 8N1. The eye sweep for behavior check 3 adds 300 m and 1000 m
  and 10 Mbit/s so the eye can be seen closing.
- **Why:** The four cases were proposed in the scope doc and put to Sam. The sweep extension is
  needed because no Sam case is expected to close the eye (rule of thumb: length x rate under
  1e8 m bit/s keeps RS-422 open).
- **Evidence:** scope doc open question "M1 test cases"; `validation/m1_gate.py` (CASES,
  SWEEP_LEN, SWEEP_BAUD).
- **Who decided:** Four cases: Sam, 2026-12-01, "Go" (answering "Something like 10 m and 100 m
  at 115.2 kbit/s and 1 Mbit/s would work. Want me to go with those?"). Sweep extension and
  PRBS-7 data: Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-01: Cable is a generic 24 AWG, 120 ohm, PE twisted pair

- **What:** Z0 120 ohm, velocity factor 0.66 (5.05 ns/m), loop DC resistance 2 x 84.2 mohm/m,
  wire radius 0.2555 mm, skin effect from round-wire physics. Model note:
  [[Cable 24AWG 120 ohm]].
- **Why:** Sam did not name a cable; 24 AWG 120 ohm pair (Belden 9841 class) is the usual
  RS-485/422 cable. Coordinator suggested 24 AWG.
- **Evidence:** `src/quirket/bridges/cable.py` defaults.
- **Who decided:** Claude, confirmed: no. Replace with the real cable's datasheet when known.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
