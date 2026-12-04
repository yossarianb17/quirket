---
area: numerics
learned: 2026-12-04
milestone: M7-app
---
# Unchecked first step after a breakpoint

## What happened
A PNP emitter follower driven by a 3 V to 6 V step was 16 mV off ngspice for the whole run
after the edge. The step after a breakpoint restarts the history with one backward-Euler
step, and the error estimate needs two past points, so that first step was taken at the
size the step control proposed and never checked. With nonlinear junction charge it landed
on a slightly wrong state, and the circuit's slow time constant carried the error on.

## Why it matters elsewhere
Any engine whose error estimate needs history has an unchecked step at every breakpoint:
every PWL corner, clock edge and digital event. Linear circuits hide it; transistors and
diodes with stored charge expose it.

## Do this
- Check the first step after a breakpoint by step doubling (one step of h against two of
  h/2) and reject it like any other step (`Engine.run`, `quirket.core.engine`).
- Compare a new nonlinear block's switching transient, not just its bias, against ngspice.

## Evidence
- `tests/test_devices.py::test_pnp_matches_ngspice` (now within 2 mV; 0.05 mV seen); the test
  suite's run time did not change.
