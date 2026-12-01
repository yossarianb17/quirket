---
area: numerics
learned: 2026-12-01
milestone: M6-rf
---
# Newton must not converge while a junction is limited

## What happened
A diode fed from 3 V through 1 kohm settled at 3.0 V at DC. The first iterates were limited
by pnjlim, the node voltage did not move between two iterations, and the convergence test on
the unknowns alone said "done". The AC check against ngspice exposed it (wrong small-signal
resistance); transient benches had not, because later steps re-converged.

## Why it matters elsewhere
Any element that limits its own controlling voltage (diodes now; transistors and RF
nonlinear blocks in stage C) can fool a test that only looks at the change in x.

## Do this
- A limiting element sets `limited`; Newton converges only when no element is limited
  (SPICE's "noncon").
- Check a bias point against ngspice .op whenever a new nonlinear block arrives.

## Evidence
- [[Run 20261201-m6a-checks]] A4; `tests/test_rf.py::test_diode_bias_and_small_signal_resistance`.
