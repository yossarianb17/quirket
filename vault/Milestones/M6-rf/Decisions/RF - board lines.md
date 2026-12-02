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

## 2026-12-02: D1 fixes from the two-board rerun (reach, systems, speed)

- **What:** (1) `distribute` takes every modelled net the envelope carries (`rf_reach`: an RF
  pin's net, grown through two-terminal passives, stopped by digital or active pins), the same
  rule as `Circuit._partition`, not only nets whose pins are all RF. (2) `RFTraceNetwork`
  names its line nodes through `Builder._n`, so a board in a system keeps its prefix and the
  links' joins (with the M7 node alias). (3) `SolvedLine.at(f)` memoises Zc and gamma per
  frequency and `line_from_xs` shares one `SolvedLine` per cross-section through the layout
  cache.
- **Why:** rerun of the LNA and SP4T boards (Sam's two-board demo): on the LNA only RF_IN
  became lines (LIM_OUT and LNA_IN carry a DC-block capacitor); linked boards with lines
  failed (unprefixed nodes, "frequency-domain only on non-RF nets"); an S-parameter sweep
  with held-data checks (25 solves) re-evaluated every closed form per line and frequency.
- **Evidence:** `tests/test_rf_board_system.py`: two linked boards with lines equal the
  cascade of solved lines and the parts to |dS21| 1.6e-11; BER on that path has its S21 gain
  and the ideal Eb/N0 (0.01 dB); fails without (2). SP4T C band, 24 points: 42.7 s to 4.1 s,
  same results. The rerun's C-band loss (10 to 117 dB on copper and lines) is not a line
  problem: M5's net graph does not join a via to the pad it sits in (FL3), so the filter pin
  was tied ideally to the switch pin with the trace as an open stub; handed to the copper
  owner (M5 files, not edited here). With a scratch fix: 4.4 to 5.0 dB copper, 5.6 to 6.4 dB
  lines; the ~1.2 dB more is dielectric loss, which lumped cells lack (the board's hand
  cascade had 1.66 dB of line loss in C band).
- **Limits:** as D1. `rf_reach` counts a block as passive only if it is a two-terminal R, L or
  C block.
- **Who decided:** Sam asked for the rerun gaps fixed natively (via the coordinator); method:
  Claude, confirmed: no.
- **Supersedes:** none (the "block pins all RF" rule of the D1 entry is widened).

## History
| date | decision | replaced because | who |
|---|---|---|---|
