# Decisions: core / solver

## 2026-12-01: Our own MNA solver (option B); ngspice only as the test reference

- **What:** Write the analog engine ourselves in Python: modified nodal analysis, implicit
  integration (trapezoidal, with Gear-2 available for ringing-prone nets), Newton iteration for
  nonlinear blocks, variable time step that shrinks around signal edges, and breakpoints so the
  solver lands exactly on digital edges. numpy + scipy sparse LU. ngspice (driven by InSpice)
  runs only in the test suite as the reference oracle.
- **Why:** The pin API is the product, and no existing engine exposes Python blocks at their
  pins. Implicit integration stays stable on stiff boards (1 pF nodes next to 10 us bits).
  Wrapping ngspice (C) would push custom parts into C code models or Verilog-A and call Python
  every Newton iteration, which is slow. PathSim (D) is signal-flow, not conserving nets.
  Fixed-step explicit (A) blows up on stiff nets.
- **Cost accepted:** We own convergence, step-size control and their bugs. Every phase gate
  compares against ngspice before results are trusted. Speed is revisited after phase 2
  (numba or a compiled stamp kernel) if a board-level run takes over a minute.
- **Evidence:** Scope doc, "Architecture options" section 1
  (https://claude.ai/artifact/8LnsaTsQhJNTqCQaPp7thB); tool re-check
  [[Existing tools (2026-12)]].
- **Who decided:** Sam, 2026-12-01. Options B and C were explained to him with B recommended;
  he replied "lets do it".
- **Supersedes:** none

## 2026-12-01: LTE tolerance scales with the largest unknown of each kind

- **What:** The step-size test compares each node's truncation error with reltol times the
  largest node voltage (and each inductor current with reltol times the largest inductor
  current), plus the absolute tolerance, instead of reltol times that unknown's own size.
- **Why:** Internal nodes of the cable loss ladders sit at millivolts; per-unknown relative
  tolerance held the lossy 100 m run at 0.1 ns steps (77 % of steps under 1 ns). With the
  change steps halve and the reference benches still pass; the M1 gate measures the result.
- **Evidence:** `src/quirket/core/engine.py` (LTE block, `Engine.limiter` counts which unknown
  forces rejections); M1 run 20261201-m1-gate.
- **Who decided:** Claude, confirmed: no. Refines Sam's option B decision; does not replace it.
- **Supersedes:** none

## 2026-12-01: Newton converges only when no element is still limiting

- **What:** Elements that limit their controlling voltage (Diode via pnjlim) report
  `limited`; `Engine._newton` accepts a solution only when the change in x is within tolerance
  and no element is limited.
- **Why:** A forward-biased diode settled at the open-circuit voltage at DC: x did not change
  between two limited iterates. Found by the M6 AC check against ngspice.
- **Evidence:** [[Run 20261201-m6a-checks]] A4; [[Newton must not converge while a junction is
  limited]]; full test suite unchanged otherwise.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none (adds to the Newton description above)

## History
| date | decision | replaced because | who |
|---|---|---|---|
