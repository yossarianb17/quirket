# Decisions: Layout / stage D plan

## 2026-12-02: stage D scope and gates (coupling, vias, return paths), off by default

- **What:** Sam approved stage D on 2026-12-02 ("lets queue all these tasks"), relayed by the
  coordinator: general for any board and off by default, like stage C. Parts:
  1. `CoupledInductors` engine element (an inductance matrix over n branches), exported to
     SPICE as L and K lines.
  2. Coupled cross-sections: the 2D solver gives the Maxwell C matrix and, from the air
     solution, the L matrix for two or more traces.
  3. Coupling extraction: parallel segments of two modelled nets on one layer, within
     `couple_gap` (default 3 times the trace-to-plane height), are cut at the ends of their
     overlap into coupled sections. Each becomes cells with mutual C between the nets and
     mutual L (K) between their inductors. Turned on by `[layout] coupling = true`.
  4. Vias: each signal via becomes per-layer nodes joined by barrel R and L, with pad
     capacitance (closed forms, cited), in place of the stage C ideal join.
  5. Return-path findings, no circuit change: segments over a gap in their reference plane;
     signal vias that change reference plane with no via of the reference net within
     `stitch_max` (default 1 mm); segments with no reference plane. Each finding carries net,
     layer, x, y and text, for the app's layout view (shared JSON through
     `LayoutReport.to_dict()`).
- **Gates (stated before running):**
  - G7a: engine, coupled cells vs ngspice (K elements) on the identical netlist: 1 % of p-p
    after a 50 ps slide, crossings within 50 ps.
  - G7b: lumped coupled cells vs exact coupled lines (modal solution, frequency domain) on a
    rev C pair bench: victim near-end and far-end waveforms within 2 % of the aggressor p-p,
    50 ps.
  - G4a: coupled solver vs Cohn's exact edge-coupled stripline (zero thickness), even and odd
    Z0: 1 %.
  - G4b: coupled solver vs openEMS on a rev C pair cross-section, odd and even Z0 3 %,
    delay 2 %.
  - G4c: via L and C closed forms vs openEMS on a rev C via: 20 % (milestone plan).
  - Findings: unit tests on synthetic boards with a known gap, a known unstitched layer change
    and a stitched one.
  - G6 (measured 5 V at a VCC pin) stays open until a built board and a meter exist.
- **Why:** coupling and via inductance are what change conclusions on faster boards (crosstalk,
  pair impedance, via ringing); the return-path checks are cheap and useful on any board. Each
  part is general (any KiCad board and stackup); rev C is the example.
- **Evidence:** [[Run 20261202-m5c-checks]] (stage C as the base).
- **Who decided:** Sam approved the stage ("lets queue all these tasks"); scope and gates:
  Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
