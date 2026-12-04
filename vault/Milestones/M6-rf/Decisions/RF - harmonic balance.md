# Decisions: RF / harmonic balance and the device-level envelope

## 2026-12-04: time-sample harmonic balance on the transient engine, and an envelope over it

- **What:** `quirket.core.hb`. Every unknown at N = 2K + 1 samples over one carrier period;
  the transient engine's own stamps (static G and C, `stamp_nl`, `stamp_q`, `stamp_tv` held
  over the period) with the fast derivative spectral (circulant D); lines and S-parameter
  blocks by `stamp_ac` at each harmonic. Newton over all samples, per-sample junction state,
  one step of iterative refinement per solve, source stepping for the steady state.
  `Circuit.harmonic_balance(f0, K).steady()`; `.envelope(stop, step)` steps slow time in whole
  carrier periods (BDF2 or BE on C x + q), halving to a quarter on a failed step, the logic
  run between steps, watches on harmonic 0. Benches: `[bench.X.envelope] f0, harmonics, step,
  method`; `Board.carrier(net, k)`. `settle_logic` (a run / bench setting, off by default)
  starts a run from a DC point the logic agrees with.
- **Why:** an AGC loop on a transistor-level IF amplifier changes over 100 ms while its
  carrier is 12 MHz: a transient needs about 10^8 steps. The M6 envelope (B1, B3) is for RF
  blocks and runs one way (transient to RF); this one solves devices and couples both ways.
  Collocation keeps every device model unchanged (no frequency-domain device code).
- **Evidence:** `tests/test_harmonic_balance.py`: BAT54 detector steady state within 1 mV of an
  ngspice transient (2.9 V p-p); MMBT3904 stage clipping at both rails within 1 % of its 9.8 V
  swing (K 25); envelope through 0.5 / 2 / 1 V amplitude steps 1.2 mV rms, 8 mV max from
  ngspice over a 1 V swing (gear2, 5 periods a step; error falls with the step). On a 709-
  unknown board the envelope agreed with a transient run to a few mV over 2 ms.
- **Limits:** one carrier (an offset tone rides on the envelope); harmonics above K alias;
  frequency-domain elements quasi-static in slow time; events land on slow steps; dynamics
  faster than a few periods (a detector charging in one cycle) are not resolved.
- **Who decided:** Claude, from Sam's "Is 2 an intimidating enough dev that it's not worth just
  cracking at it now"; the design is confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
