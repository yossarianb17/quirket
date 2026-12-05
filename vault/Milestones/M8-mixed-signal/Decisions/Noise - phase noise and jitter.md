# Decisions: Noise / phase noise and jitter

## 2026-12-05: Phase noise profiles, jitter budgets and jitter in the transient

- **What:** `quirket.phasenoise`: `PhaseNoise` (L(f) points, power law between them in dB vs
  log f, levels held beyond them; exact integrals), `integrated`, `phase_rms`, `jitter(f1, f2)`,
  `scaled(n)`, `+` (powers add), `leeson(...)`, `pll(ref, vco, n, f_n, zeta)` (type-2
  second-order loop), `reciprocal_mixing`, `blocker_limit`, `snr_jitter`, `adc_snr`,
  `sine_snr`, `tie(...)` (TIE drawn from a profile: each FFT bin carries the profile's exact
  power over its width) and `measure_jitter(clock)` (TIE against a least-squares edge grid;
  rms, peak-to-peak, period, cycle-to-cycle; L(f) from the TIE by Welch). Bench clocks take
  `jitter` (s rms, white), `phase_noise` (points) and `seed`. `comms.sync.PhaseNoise` (stage
  E2's mask) is now a subclass, so there is one profile type. Reports have `passed`,
  `summary()`, `curves()`; `t.report(name, report)` puts any of them in a project test.
- **Why:** Gap 6 of [[M8-mixed-signal]]: clock and LO quality decide ADC SNR and receiver
  blocking, and a design review needs both the budget (data sheet figures) and the board's own
  clock in a run. Held levels below the first point match E2's mask (one rule in the codebase);
  extending the first slope was the other choice.
- **Evidence:** `tests/test_phasenoise.py`: power-law integrals exact (1e-12), Leeson formula
  0.05 dB, loop limits and |H|^2 shaping 0.05 dB, reciprocal mixing closed form, TIE drawn
  from a profile has its jitter (2 %, 400 draws) and spectrum (1 dB); a bench clock with
  50 ps white jitter measures 50.2 ps rms, sqrt(2) and sqrt(6) for period and cycle-to-cycle
  (3 %); a 16-bit ADC on a 50 MHz bench clock with 20 ps jitter sampling 9.9 MHz in the
  transient gives 58.04 dB against 58.02 dB predicted (1 dB stated).
- **Not yet:** a jittered source inside an RF envelope run (the LO of a mixer block), divider
  and PFD floors beyond one in-band number, phase noise of an oscillator simulated from its
  circuit (Leeson needs Q and NF given).
- **Who decided:** Sam asked for the gap closed ("start a pr on the features for bullet two");
  design Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
