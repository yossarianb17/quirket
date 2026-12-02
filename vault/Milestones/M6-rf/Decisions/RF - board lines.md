# Decisions: RF / lines from board geometry (stage D)

## 2026-12-02: D1, RF-only layout nets as distributed lines from M5's solved cross-sections

- **What:** `quirket.rf.board`. `SolvedLine`: M5's field-solved quasi-static Z0 and eps_eff
  of a segment's cross-section (mask, coplanar fill included), with Kirschning-Jansen
  dispersion for microstrip (closed-form ratios applied to the solved values; w / h and er of
  the dielectric to the plane), TEM for stripline and embedded lines; conductor loss
  (Hammerstad-Jensen, roughness) and dielectric loss (filling factor). `distribute(circuit,
  report, pcb)` replaces M5's lumped cells, on nets whose block pins are all RF, by one line
  per routed segment along each section, same nodes; vias stay series R, L and pad C. In a
  project: `[rf] board_lines = true` next to `[layout]`.
- **Why:** lumped cells have a cutoff and no dispersion or frequency-dependent loss. Reusing
  M5's extraction keeps one geometry source (the approved split) and works for any imported
  board through the project, not a per-board script (Sam, 2026-12-02: "we need to prioritize
  the good design of the app").
- **Evidence:** [[Run 20261202-m6d-lines]]: vs openEMS 3 to 10 GHz, microstrip Z0 0.97 %,
  eps_eff 1.9 %, stripline Z0 2.2 %, eps_eff 1.5 %; board net = one line to 7e-11.
  `tests/test_rf_board.py`. The openEMS bench ran on Sam's desktop (openEMS 0.37.0); its
  results fall 15 to 20 % below 3 GHz on both meshes (setup, not traced), so the gate starts
  at 3 GHz. A first comparison was looked at before the gate script was written; the
  tolerances come from the reference's own scatter (stripline ripple 2.8 %).
- **Limits:** dispersion not gated (thin substrates: under the reference scatter; needs a
  thick-substrate case); loss not gated; bends, steps, tees not modelled; coupled stretches
  stay M5's lumped coupled cells.
- **Who decided:** Sam approved the split and D ("Approve split, start D") and the desktop
  openEMS run ("can we do the openEMS verification on my desktop"); method: Claude,
  confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
