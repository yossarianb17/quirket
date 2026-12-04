# Decisions: SI / lossy lines in the transient

## 2026-12-04: Lossy lines run in the transient as a fitted passive network of delay lines

- **What:** Any line model with `zc(f)`, `gamma(f)` and `r_dc()` (RLGC, microstrip, board
  copper's `SolvedLine`) runs in a transient (`quirket.core.lossyline`): per-metre Z and Y
  are fitted over `f_min .. line_fmax` (default 20 GHz) as `R0 + jw Linf + sum Rk || Lk` and
  `G0 + jw Cinf + sum (Gk series Ck)` by non-negative least squares on the real part, 2 corners
  per decade, the lossless term set so the imaginary part matches at `line_fmax`. `R0` is the
  model's DC resistance. The lossless part is ideal delay lines; the loss is lumped between
  them: cells of `line - Z - Y`, each at most `1 / line_fmax` long in delay. `ACLine` (the
  lossy-line element) expands to this in `Circuit._setup` for a transient and writes it as
  SPICE; AC and S-parameters keep the exact closed form. New block `TransmissionLine`
  (analog pins; lossless: the exact delay line). `Circuit.run(line_fmax=...)`, `[run]
  line_fmax`. Lines in such chains interpolate their history to second order
  (`TLine.quadratic`, off for a single line: it overshot a sharp edge in the cable bench).
- **Why:** Gap 4: lossy lines were AC-only, so a transient with board copper or a lossy trace
  stopped with "frequency-domain only". Alternatives: pole-residue recursive convolution
  (Branin with fitted Yc and H, the W-element way: fewer unknowns, but DC is ill-posed with
  G = 0 and passivity needs enforcing); a plain RLGC ladder (lumped L and C give dispersion
  error and need far more cells). Fitting the real part and anchoring the imaginary part at
  the top of the band makes the network causal even when the model is not (constant tan d
  with constant C, or skin resistance without its internal inductance).
- **Evidence:** `src/quirket/core/lossyline.py`, `src/quirket/blocks/lines.py`,
  `tests/test_lossy_line.py`: 200 ps pulse through 0.3-0.5 m of skin-effect and lossy
  dielectric line against the inverse FFT of the exact two-port of a causal model, 1 %
  stated, 0.28-0.44 % seen (1.1-1.6 s a run); DC resistance exact (1e-6); the same network in
  ngspice 42, 0.5 mV stated, 0.07 mV seen; microstrip delay within 5 %. Cell count against
  error: 37 cells 0.33 %, 147 cells no better in time (the history interpolation was the
  limit, fixed by the second order).
- **Not yet:** coupled lines (crosstalk) in the transient, S-parameter blocks in the
  transient (the same fitting would apply), loss on the return conductor.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
