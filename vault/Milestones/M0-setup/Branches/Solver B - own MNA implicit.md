---
milestone: M0-setup
branch: Solver B - own MNA implicit
verdict: adopted
verdict_date: 2026-12-01
---
# Branch: Solver B - own MNA implicit

**Verdict:** adopted (2026-12-01, Sam chose option B). Stable on stiff nets with full control of the Python pin API.

## Idea
Own MNA, implicit (trapezoidal / Gear-2), Newton for nonlinear parts, variable step with breakpoints.

## For / against
| For | Against |
|---|---|
| Stable on stiff nets; Kirchhoff holds; full control of the Python API; steps shrink only at edges | We own convergence and step control; needs validation against ngspice |

## Evidence
- Scope doc, "Architecture options" section 1. Decision: [[Core - solver]].
