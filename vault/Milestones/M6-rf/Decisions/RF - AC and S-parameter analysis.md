# Decisions: RF / AC and S-parameter analysis

## 2026-12-05: data asked for outside its range is held and flagged, not a stop (project default)

- **What:** each `Network` has an `outside` policy: `"error"` raises (the Python API default,
  now with a message naming the fix), `"hold"` gives the edge point's S there and records the
  span asked for (`held_span`). A project sets it for every S-parameter data set of the
  circuit it builds, KiCad or Python board alike (`quirket.rf.outside.apply` walks the built
  blocks): `[rf] outside`, default `"hold"`, and per part `[blocks] FL1 = { ..., outside =
  "error" }` (the part wins); a system of boards applies its own `[rf] outside` to boards that
  set none. `Board.sparams` / `gain_db` in a test re-solve with `unknown_tol_db = 0.5` when a
  held part lacks data in the sweep, and the test reports once, in `data_warnings` (CLI, run
  report) and `data_outside` (manifest): each part held with its data range and span asked
  for, and each result entry that depends on held data by more than 0.5 dB, per bench and
  frequency. The app's S-parameter test keeps its own `outside` choice ("error" now overrides
  the project's hold). Also fixed on the way: a second `Board.sparams` call on a run with an
  RF side took the no-RF branch and failed.
- **Why:** PCB team trial (2026-12-05): a filter file ending at 3 GHz on an unselected path
  stopped a whole sweep of a private trial board. Holding is needed to
  solve any sweep wider than one vendor file; flagging (2026-12-02 entry below) keeps a held
  value from passing as a result. Extrapolating the trend was rejected: vendor files end where
  filters change behaviour (second passbands), so a trend is no better than a held edge and
  looks more certain than it is.
- **Evidence:** `src/quirket/rf/network.py`, `src/quirket/rf/outside.py`,
  `tests/test_rf_outside.py` (held S equals the edge data exactly; a path part held flags
  S21 only above its data; an isolated held part does not flag S21; error per project and per
  part; Python board in a system gets the same policy; CLI and manifest carry the warnings).
  A local re-run of the private trial board that hit the gap now completes its sweep; its
  results stay in the project files, not in the repo.
- **Who decided:** Sam asked for the gap to be closed ("A filter file that's shorter than the
  sweep stops the whole run"); hold-and-flag as the default, Claude, confirmed: no.
- **Supersedes:** the clause "`Network.interp` still refuses to extrapolate" of the
  2026-12-02 entry (it now holds under the "hold" policy); the rest of that entry stands.

## 2026-12-02: data ranges travel with networks; results past the data are flagged unknown

- **What:** `Network.data_range` is the measured range (kept by `interp`, `renormalized`,
  narrowed by `cascade`). `Network.extended(f_lo, f_hi)` holds the edge points past it.
  `Circuit.sparams`, `Envelope.snapshot` and `Envelope.leakage` take `unknown_tol_db`: each
  S-parameter block used past its data is replaced there by a matched absorber, an open, a
  short and (two-ports) a thru; an entry any of them moves by more than the tolerance is
  `unknown`. `Network.interp` still refuses to extrapolate.
- **Why:** a band-select board's leakage figure at 4.775 GHz came from a vendor file held
  flat 25 MHz past its end, while the file was rising 2.7 dB per 10 MHz into the filter's
  second passband. Holding is needed to solve wide sweeps at all; reporting a held value as a
  result is not. Replacing the block by extremes shows whether the answer depends on it (a
  path isolated by the switch does not).
- **Evidence:** E8 in [[Run 20261202-m6e2-checks]]; `tests/test_comms.py`.
- **Who decided:** Claude, after the scoping review questioned that leakage figure;
  confirmed: no.
- **Supersedes:** none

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
| 2026-12-02 | `Network.interp` always refuses data outside the range | a short vendor file stopped whole sweeps (trial, 2026-12-05) | Claude |
