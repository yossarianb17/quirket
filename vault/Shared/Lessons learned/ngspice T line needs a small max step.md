---
area: tooling
learned: 2026-12-01
milestone: M1-RS422-channel
---
# ngspice T line needs a small max step

## What happened
With max step TD/2 (25 ns on 10 m), ngspice's lossless T line put the receiver edges ~160 ps
late against a converged answer; with a 1 ns max step it agreed with Quirket within ~15 ps.

## Why it matters elsewhere
Every reference run with transmission lines; the error looks like a solver bug in the code
under test.

## Do this
- Reference runs with T lines use max step min(1 ns, TD/2), or check convergence by halving it.

## Evidence
- `validation/m1_gate.py` (`ng_maxstep`).
