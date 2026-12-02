# Decisions: RF / phase noise and sync loops (stage E2)

## 2026-12-02: E2, LO phase noise from a mask and a tracking receiver

- **What:**
  - *Phase noise.* `PhaseNoise(mask)`: L(f) in dBc/Hz at offsets, straight on log f between
    points, held outside. phi(t) by shaping white noise with sqrt(L(|f|)) (two-sided
    S_phi = L, small angle) on an FFT grid of 4x the record, cut to the record (no forced
    periodicity). `variance(f1, f2)` integrates the piecewise power law exactly.
  - *Loops.* `LoopReceiver(link, carrier=Loop(bn), timing=Loop(bn), phase_noise, cfo_hz,
    sco_ppm, settle)`: Gardner timing (2 samples a symbol, Hann-sinc interpolation of the
    matched filter output) then a decision-directed carrier detector Im(y conj d), each a
    second-order PI loop with gains from B_L and zeta (Rice 2009, app. C). Detector gains are
    measured on the noise-free signal, so B_L holds for any channel. Starts locked at the
    reference timing and phase (a preamble); counts errors after `settle` symbols.
  - *Predictions.* `residual_phase_var()`: sum S_phi |E(f)|^2 of the linear loop;
    `ber_gaussian_phase(ebn0, sigma)`: QPSK / BPSK averaged over a Gaussian phase error.
  - *Cycle slips.* A block with 40 % of 64 symbols in a row wrong is flagged; slipped blocks
    stay in the BER (no differential coding or pilots to undo them) and are reported.
- **Why:** E1's reference receiver finds timing and phase once with the known symbols, so it
  hides LO phase noise and offsets. A real demodulator tracks them with loops whose bandwidth
  trades phase noise (wide loop) against noise jitter (narrow loop); BER needs both. Measuring
  the detector gains keeps the loop bandwidth honest when the board's filtering changes the
  pulse.
- **Evidence:** [[Run 20261202-m6e2-sync]]: synthesis 0.13 dB / 1.2 %, loop residual vs
  linear theory 3.6 %, offset transient 0.4 % of peak, noise jitter 0.03 %, both loops with
  2 kHz and 50 ppm offsets 0.05 dB from QPSK theory, phase noise BER 0.09 dB from the
  Gaussian-phase prediction; `tests/test_sync.py`. First scratch run failed
  two rows for estimator reasons, fixed before the gated run: the largest of 10 000 single
  Welch bins (0.53 dB, scatter 0.15 dB a bin) now compared in twentieth-decade bands; the
  "final phase error" took the max over the pulse's own residual ISI (2e-3 rad, the same
  with no offset), now the mean, and the transient is compared after removing a run with no
  offset.
- **Limits:** acquisition and false lock (starts locked), resolving slips, phase noise
  faster than the symbol rate (applied, not gated), QAM (BPSK and QPSK only).
- **Who decided:** Sam approved the stage order ("lets queue all these tasks"); the method:
  Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
