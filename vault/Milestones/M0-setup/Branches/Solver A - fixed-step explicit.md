---
milestone: M0-setup
branch: Solver A - fixed-step explicit
verdict: rejected
verdict_date: 2026-12-01
---
# Branch: Solver A - fixed-step explicit

**Verdict:** rejected (2026-12-01, Sam chose option B). Unstable on stiff circuits; fine for pure digital.

## Idea
Each block updates from the previous step's pin values at a fixed step.

## For / against
| For | Against |
|---|---|
| Matches the original idea; trivial to write | A 1 pF node next to a 10 us bit forces sub-picosecond steps or it blows up |

## Evidence
- Scope doc, "Architecture options" section 1. Decision: [[Core - solver]].
