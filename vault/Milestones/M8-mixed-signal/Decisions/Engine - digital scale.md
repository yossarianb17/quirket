# Decisions: engine / digital scale

## 2026-12-04: Digital lookahead: logic events that change nothing analog do not stop the analog step

- **What:** `Engine.run` no longer treats every digital event time as a breakpoint. It solves
  each analog step from its own error control, then runs the digital events and watch
  crossings inside the step in time order (`Engine._digital_in_step`). An event that changes an
  analog element (a driver stage or switch command; elements call `Element.notify(t_start)`)
  cuts the step at that instant: the digital side stops there and the step is re-solved to it
  with the same integration formula, and it is a breakpoint as before. A block that reads a
  voltage inside the step gets the step solved to that instant (as exact as landing on it).
  Watch crossings are placed by regula falsi on solves inside the step, not a straight line
  across it. `Circuit.run(digital_lookahead=False)` (and `[run] digital_lookahead = false`)
  keeps the old landing engine.
- **Why:** Every digital event was an analog breakpoint that restarted backward Euler at about
  1 ns and dropped the step history, so a fast clock in pure logic set the analog step for
  the whole board. Gap 1 of [[M8-mixed-signal]]. Alternatives: classify blocks as pure logic
  ahead of time (misses blocks that read voltages or drive stages only sometimes); run the
  digital side ahead with rollback (the kernel cannot roll back). Detecting analog changes as
  they happen needs no rollback: nothing analog has moved before the cut.
- **Evidence:** `src/quirket/core/engine.py`, `tests/test_digital_lookahead.py`,
  `validation/m8a_checks.py`, [[Run 20261204-m8a-checks]]: 15x fewer steps on a 250 MHz clock
  bench; voltages, driver edges, clocked reads and watch chains within the stated tolerances
  of the landing engine and a scipy reference. A watch crossing inside a long step is now as
  accurate as the analog tolerance (reltol), where a busy clock used to force tiny steps.
- **Who decided:** Claude, confirmed: no. Ranked first by the gap assessment; Sam asked to
  "start tackling those big engine gaps".
- **Supersedes:** none (refines [[Core - solver]]: breakpoints still land on driver commands)

## History
| date | decision | replaced because | who |
|---|---|---|---|
