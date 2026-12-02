# Decision log: summary

The full log (one row per decision, appended) is [[Decision log]]; it is over 15 KB, so read
it by milestone section or search it. Detail of each decision lives in the milestone's
`Decisions/` notes; the milestone notes give the decisions in force.

| milestone | rows (2026-12-02) | where the decisions in force are |
|---|---|---|
| all (rules, process) | 8 | [[Rules card]] |
| M0-setup | 9 | [[M0-setup]] |
| M1-RS422-channel | 10 | [[M1-RS422-channel]] |
| M2-board | 6 | [[M2-board]] |
| M3-kicad-import | 6 | [[M3-kicad-import]] |
| M4-viewer | 8 | [[M4-viewer]] |
| M5-layout | 4 | [[M5-layout]] |
| M6-rf | 18 | [[M6-rf]] (stages A, B1, B2, E1 pass) |

Standing rules from Sam that shape many rows: code through PRs with main green; nothing feeds a
design conclusion before a validation run; no board design files in the repo (rev C is the one
example board); the app is the goal and boards are examples for building tools.

Most recent (2026-12-02, M6-rf): networks carry their data range and results past it are
flagged unknown; BER tables per band and leakage matrices became library tools.
