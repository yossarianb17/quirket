# Decisions: Layout / cross-sections

## 2026-12-02: per-segment cross-section from the stackup, solved by a 2D finite-volume solver

- **What:** `Stackup.from_pcb` reads any KiCad stackup (copper, dielectric thickness, er,
  tan d; mask thickness, er 3.3 when the file gives none). `cross_section(pcb, st, seg)` finds
  the reference plane above and below each segment as the nearest copper layer whose fill (any
  net: ground and power pours both return current) lies under it, sampling five points along a
  straight segment (short pieces often have their middle over a via antipad); same-layer fill
  of other nets within 1 mm beside the trace becomes coplanar ground (rays square to the
  segment). Kinds: microstrip (outer layer, one plane), stripline (planes both sides),
  embedded (inner, one plane), none (no fill under it; no line model). Other nets' tracks are
  left out until stage D. `xsection.solve` is a finite-volume Laplace solver on a graded grid,
  C from stored energy with and without dielectrics, then Z0, eps_eff, L, delay; DC
  resistance rho / (w t). Outer copper level is air beside the trace; inner copper level is the
  thicker neighbour's resin. Results are cached by cross-section.
- **Why:** quasi-static is enough for stage C's lumped and `TLine` sections and is fast
  (about 1 s per distinct cross-section); one solver covers microstrip, stripline, offset
  stripline, coplanar fill and mask without a formula per case. Alternatives: closed forms
  per kind (no offset or coplanar coverage); openEMS for every segment (minutes each).
- **Evidence:** [[Run 20261202-m5b-checks]]; `tests/test_xsection.py`. Found on the way: an
  openEMS model with two planes and magnetic side walls carries a second TEM mode between the
  plates (fixed with PEC walls), and a PEC sheet placed on a PMC wall is lost; openEMS's MSL
  port current probe suits a zero-thickness strip only, so the bench uses its own probes three
  planes 3 mm apart.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
