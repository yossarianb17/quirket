# Decisions: SI / coupled lines

## 2026-12-05: n coupled lossy lines: exact in AC, modal in the transient

- **What:** `quirket.core.mtline`: `MTLParams` (per-metre l, c matrices; r, r_skin, g, tan_d;
  `pair(z_odd, z_even, eps_odd, eps_even)`), element `MTLine`, block `CoupledLines` (up to 8
  conductors, pins A1..A8, B1..B8, REFA, REFB). AC and S-parameters: exact at each frequency
  (`Gamma = sqrtm(ZY)`, `Zc = Gamma^-1 Z`, `P = expm(-Gamma l)`, characteristic relations at
  both ends). Transient: modes from `eigh(l, c^-1)`, each mode a delay line or the fitted
  lossy network of [[SI - lossy lines]], ideal transformers to the conductors; modal loss keeps
  the diagonal, the rest of the DC resistance is lumped half at each end (DC exact).
  `TLine.propagate`: a corner in the wave entering a line lands a step where it arrives (on
  for coupled lines' modes: whole-mode delay for lossy chains).
- **Why:** Gap 4 follow-up: crosstalk and diff pairs in the transient with loss. Modal
  decomposition with transformers reuses the validated TLine, lossy-line fit and SPICE forms.
  Alternatives: a full-matrix method of characteristics element (more engine work, same
  modal limits with loss), the lumped coupled RLC cells of the layout (dispersion error).
  Without breakpoint propagation the default step took 170 points for 8 ns and missed the far
  end edge (4.8 mV); with it, 568 points and 0.43 mV.
- **Evidence:** `tests/test_coupled_lines.py`: against the inverse FFT of the exact solution:
  lossless inhomogeneous pair 0.43 mV of a 0.5 V step (1 mV stated); three unequal conductors
  with unequal R, 0.41 mV at a 4 ps step (1 mV stated), 6.3 mV default (10 mV stated, the
  edge needs steps of rise / 10); with skin effect 5.8 mV (8 mV stated; 14 % modal skin
  coupling left out). ngspice CPL (independent): within 15 mV (CPL is itself 12 mV from the
  exact solution; Quirket 0.8 mV). Modal network in ngspice 0.5 mV. Mode impedances and
  delays of the pair formulas 1e-12; DC exact; Sdd21 phase of the odd mode 1e-9.
- **Not yet:** the layout's coupled clusters as `MTLine` instead of lumped cells, broadside
  coupling, frequency-dependent modal transforms (strongly inhomogeneous lossy lines).
- **Who decided:** Sam asked for the gap closed; design Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
