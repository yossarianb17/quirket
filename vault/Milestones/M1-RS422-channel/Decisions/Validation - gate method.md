# Decisions: validation / gate method

## 2026-12-01: How "within 1 % and 50 ps" is measured

- **What:** Voltage: on TXA, TXB, RXA, RXB, the largest |Quirket - ngspice| after letting either
  trace slide up to +/-50 ps ("tube" error) must be at most 1 % of the ngspice peak-to-peak.
  Edges: every 0 V crossing of the TX and RX differentials and every receiver threshold
  crossing (+/-30 mV with hysteresis) within 50 ps. ngspice 42 via InSpice with
  `reltol=1e-5 abstol=1e-12 vntol=1e-8 rshunt=1e12` and max step min(1 ns, TD/2); Quirket
  reltol 1e-5 (changed from 1e-4 on 2026-12-01, see History). Netlist written by `Circuit.spice()` from the same circuit, so it is the same
  netlist by construction; the driver is a PWL-controlled B-source stage.
- **Why:** A plain point-by-point error on a 5 ns edge turns a 10 ps shift into a 1 % error;
  the tube separates timing from level. ngspice's T line drifts ~160 ps at a 25 ns step (see
  lesson [[ngspice T line needs a small max step]]).
- **Run length:** 16 PRBS-7 bytes per case, except lossy 100 m (4 bytes): ngspice's T line
  keeps its whole history and the 16-byte run did not finish in 2 h.
- **Behavior criteria:** open cable: RXD always 1 and VID >= 200 mV; terminator: overshoot
  >= 10 % without, <= 5 % with; eye: height falls with length at each baud and the 1000 m,
  10 Mbit/s eye is closed (< 0.4 V or bit errors).
- **Evidence:** `validation/m1_gate.py`, `src/quirket/compare.py`.
- **Who decided:** Claude, confirmed: no (the 1 % / 50 ps numbers are from the scope doc gate).
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | Quirket reltol 1e-4 in the gate | On lossy 100 m the RX edges moved 43 ps between reltol 1e-4 and 1e-5 (self-convergence), leaving 47-50 ps against ngspice; at 1e-5 the gap is under 15 ps | Claude, confirmed: no |
