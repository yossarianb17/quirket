# Decisions: RF / nonlinear blocks and the receive chain (stage C)

## 2026-12-02: C1, memoryless envelope nonlinearities and BER through a chain with interferers

- **What:**
  - *Blocks* (`quirket.rf.nonlinear`), on complex envelopes in sqrt(W): `y = g(|x|) x`
    (AM/AM, AM/PM), first zone only (no products near DC or 2 fc).
    - `Compression(gain_db, oip3_dbm, p1db_dbm, p=None, am_pm_deg=0)`:
      `g = G0 (1 + beta a^2 + (a/a_s)^(2p))^(-1/(2p))`; beta from OIP3 (exact at small
      signal), a_s from the output P1dB (exact). `p` (knee) defaults to the smoothest
      p >= 2 that fits both; datasheets with OIP3 less than about 9.6 dB above P1dB (a pure
      cubic) need a sharper knee (PMA3-83LN+ at 8 GHz: p = 4.75). AM/PM optional,
      proportional to compression, `am_pm_deg` at P1dB.
    - `Limiter(il_db, p_limit_dbm, p=3)`: Rapp curve, output held at the limit.
    - `Polynomial(a1, a3, a5, z0)`: exact envelope of a passband polynomial (the reference
      shape for checks).
    - Characterisation on any block: `pout_dbm`, `p1db`, numerical `two_tone`, `oip3`,
      `noise_power_gain`.
  - *Chain* (`quirket.comms.ChainLink`): the wanted signal at an absolute power (dBm at the
    antenna port), stages = linear channels, nonlinear blocks and `NoiseSource(nf)` (the
    k T0 (F - 1) of the stage after it), `Interferer`s (CW, or QPSK with an exact RRC so they
    carry no truncation sidelobes) at offsets in the same envelope. The sample rate is raised
    until third-order products of the farthest interferer do not alias into the band.
    Receiver as E1 (matched RRC, data-aided timing and gain on the noise-free output).
    BER against P_in and against P_in / (k T0 Rb), so the gap to theory is the whole chain
    penalty. Semi-analytic: margins from the noise-free run, one Gaussian noise variance at
    the decisions, either propagated (power through linear responses and each nonlinear
    stage's small-signal noise gain; default with at most one nonlinear stage) or measured
    from 8 noisy runs (default with two or more); `monte_carlo` is the reference.
- **Why:** strong signals in other bands leak through a band selector; only compression,
  intermodulation and cross-modulation turn that into bit errors, so E1's linear BER could not
  show it. Memoryless envelope blocks are the standard system-level model, are exact for
  polynomial devices, and are built from the numbers every amplifier and limiter datasheet
  gives. General library blocks; the LNA board and band selector are only the test case.
  Alternatives: Volterra / memory polynomial (needs measured data we do not have); harmonic
  balance (a solver of its own; later if a part needs it).
- **Evidence:** [[Run 20261202-m6c1-checks-2]] (and the first run, [[Run 20261202-m6c1-checks]]): envelope vs ngspice transient two-tone and
  desensitisation within 0.0003 dB; PMA3-83LN+ fit hits datasheet P1dB / OIP3 (rev E) within
  0.008 dB at five frequencies; RLM-63-2W+ holds 11.5 dBm (knee within 0.85 dB, a guess);
  chain = Friis when linear (4e-4); semi-analytic vs Monte Carlo |z| <= 1.5 with an interferer
  causing cross-modulation and with an IM3 product on the carrier. With two stages compressing
  on one blocker (C6c, +20 dBm through the limiter and the LNA) propagated noise was
  optimistic (z = 5.1 in the first run; 1.29e-4 against Monte Carlo 1.73e-4): each stage
  turns noise at f into noise at the blocker's image 2 f_b - f, and the second stage brings it
  back coherently, which adding powers misses. Measured noise (C7) agrees with Monte Carlo.
  `tests/test_nonlinear.py`, `examples/blocking_ber.py`.
- **Lessons on the way:** a truncated RRC matched filter (24 symbols) rejects a far
  interferer by only about 90 dB, so 70 dB stronger interferers left -18 dB EVM: use a longer
  span (48) or put a channel filter stage in the chain. In this ngspice build a B source's `^`
  is not a power; write products. ngspice reltol 1e-6 left a -120 dBc floor on IM5 (first
  try of C1a failed at 0.09 dB); reltol 1e-9 fixed the reference.
- **Who decided:** Sam approved the stage ("lets queue all these tasks", on the proposal of
  amplifier compression and a limiter checked against datasheets); the design: Claude,
  confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
