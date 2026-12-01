---
milestone: M0-setup
branch: Solver D - build on PathSim
verdict: rejected
verdict_date: 2026-12-01
---
# Branch: Solver D - build on PathSim

**Verdict:** rejected (2026-12-01, Sam chose option B). Signal-flow blocks, not electrical nets. Borrow scheduler and event ideas only.

## Idea
Build on PathSim's adaptive solvers and block framework (now with pathsim-rf).

## For / against
| For | Against |
|---|---|
| Good adaptive and stiff solvers and events in Python; RF add-on exists | No Kirchhoff nets; loading and bidirectional pins would have to be faked |

## Evidence
- Scope doc, "Architecture options" section 1. Decision: [[Core - solver]].
