# Decisions: Layout / plan and first target

## 2026-12-01: M5 starts on rev C RS422, in four gated stages

- **What:** M5-layout targets rev C RS422 first. Stages: A net graph and lengths; B
  cross-sections (R, L, C, G per metre, 2D field solver, plane resistance); C netlist insertion
  (pins split per net, pi sections for short segments, `TLine` for long ones, `[layout]` option
  in `quirket.toml`, off by default); D coupling, vias, return-path findings. Gates G1 to G6 as
  in [[M5-layout]]. The RF boards (SP4T rev D, LNA rev A) follow through M6 stage D.
- **Why:** rev C is public, already runs end to end, and has planes (GND on In1, 5 V on In2),
  185 vias and 16 matched pairs, so every gate can run in CI. Alternatives on the card: SP4T
  rev D first (larger effects, private results, waits on M6-D); both in parallel.
- **Evidence:** plan doc https://claude.ai/artifact/EeiYoCmdPocSQP5zq2AH12; decision card in the
  project thread, 2026-12-01.
- **Who decided:** Sam, chose "Rev C RS422 first" on the decision card; stage split, gates,
  tolerances and the M6-D split: Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
