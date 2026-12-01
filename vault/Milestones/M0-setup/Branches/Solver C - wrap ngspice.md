---
milestone: M0-setup
branch: Solver C - wrap ngspice
verdict: rejected
verdict_date: 2026-12-01
---
# Branch: Solver C - wrap ngspice

**Verdict:** rejected (2026-12-01, Sam chose option B). Rejected as the engine; kept as the reference oracle in tests.

## Idea
Use ngspice as the engine, with Python blocks via shared-library callbacks.

## For / against
| For | Against |
|---|---|
| Proven numerics from day one | Python called every Newton iteration is slow; custom parts end up as C code models or Verilog-A; two-language debugging |

## Evidence
- Scope doc, "Architecture options" section 1. Decision: [[Core - solver]].
