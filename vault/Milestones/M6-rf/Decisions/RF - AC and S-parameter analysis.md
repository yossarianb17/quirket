# Decisions: RF / AC and S-parameter analysis

## 2026-12-01: small-signal at the DC bias; ports terminated in z0 and driven one by one

- **What:** `Circuit.ac(freqs, inject)` and `Circuit.sparams(freqs, ports, z0)` reuse the
  transient engine's netlist. The digital side settles at t = 0, the DC operating point is
  solved, nonlinear elements are linearised there, and each frequency solves
  `(G + G_nl + jwC + stamp_ac(w)) x = b`. Elements get a `stamp_ac(w)` hook (default: their
  time-varying stamp at t = 0). The lossless TLine stamps its characteristic equations with
  `D = exp(-jw td)`, finite at every frequency. For S-parameters every port is terminated in
  its reference and driven by a Norton source in turn; `S_kj = 2 V_k sqrt(z0_j / z0_k) - d_kj`.
  The operating point always uses gmin >= 1e-12 S; the AC solve uses the gmin asked for.
  S-parameter, LossyLine and MicrostripLine blocks are `ac_only`: `Circuit.run` refuses them
  until stage B. The S-parameter block stamps `b = S a` on branch rows, never Z or Y, so an
  ideal thru or short works; at DC it uses the real part of S at the lowest data frequency.
- **Why:** One netlist for transient and AC keeps bias right (drivers, diodes) and lets
  ngspice .ac check the same circuit. Terminated ports never leave a floating node, unlike
  open-circuit Z measurement.
- **Evidence:** [[Run 20261201-m6a-checks]] A3, A4 (vs ngspice-42 .ac, temp matched to
  300 K), A5, A8; `src/quirket/rf/analysis.py`, `src/quirket/core/engine.py` (`Engine.ac`).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
