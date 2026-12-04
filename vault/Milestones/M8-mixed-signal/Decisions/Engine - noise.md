# Decisions: engine / noise analysis

## 2026-12-04: Small-signal noise analysis by one adjoint solve per frequency

- **What:** `Circuit.noise(freqs, out, ref=None, input=None, temp=300.15)` (module
  `quirket.core.noise`): at the DC operating point each noisy element is uncorrelated current
  sources: resistors 4kT/R, diodes 2q|I| (+ RS), BJTs 2q|Ic| and 2q|Ib| (+ RB, RC, RE), MOSFETs
  (8/3) kT gm (+ series R), driver stages and switches 4kT g in the linearised state. One
  solve of `A^T y = e_out` per frequency gives every source's transfer. Result: output PSD,
  per-element share (`top()`), gain and input-referred density from a named voltage
  source, integrated rms. Other elements add `noise_sources(x, temp)`. `Engine.small_signal`
  now builds the AC matrix for AC, S-parameters and noise alike.
- **Why:** Gap 6 of [[M8-mixed-signal]] (first part): ADC front ends and RF chains need a
  noise floor from the circuit, not an assumed figure. SPICE's method; the adjoint keeps cost
  independent of the number of sources.
- **Evidence:** `tests/test_noise.py` against closed forms: divider sqrt(4kT R1||R2) (1e-6),
  RC integrated to sqrt(kT/C) (1 %), diode shot noise x rd (1 %), common-emitter 4kT RC +
  2q Ic RC^2 and gain gm RC (1 %), common-source 4kT RD + (8/3) kT gm RD^2 (1 %). No ngspice
  `.noise` comparison yet (not installed in the cloud session): to do on Sam's machine before
  a design conclusion leans on a transistor-level noise figure.
- **Not modelled:** flicker noise (cards refuse KF, AF), behavioural amplifier and
  S-parameter block noise, phase noise and jitter from circuits (gap 6 rest), ACLR.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
