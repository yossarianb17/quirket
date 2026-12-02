# Decisions: Validation / field reference

## 2026-12-02: openEMS is the field reference for stage B cross-sections

- **What:** Stage B's per-unit-length results (Z0, delay, C and L per metre) for offset
  stripline, coupled lines and any cross-section without an exact closed form are checked
  against openEMS (FDTD) runs of a straight line section of the same stackup, Z0 and delay taken
  from the port voltages and currents, with the mesh refined until the result moves under 0.5 %.
  Our own 2D solver is still checked first against Cohn's exact centred stripline; openEMS is
  the independent reference for the rest. Plane and trace DC resistance (G3) stays on rho L/(wt)
  and a mesh-convergence check: openEMS is not a DC solver. openEMS runs are scripts under
  `validation/benches/`, run locally and not in CI (openEMS has no pip wheel; it is built from
  source).
- **Why:** Sam has used openEMS in the project that built his RF boards, so it is already
  trusted; it replaces the open question of a home-made reference.
- **Evidence:** Sam's message of 2026-12-02 in the M5 thread.
- **Who decided:** Sam, "we've leveraged openEMS in the claude project which built these boards
  so it might be sufficient. start working this in."; how it is used (line-section runs, 0.5 %
  mesh convergence, not for DC): Claude, confirmed: no
- **Supersedes:** the plan's "own 2D field solver as reference" (open question, never decided)

## History
| date | decision | replaced because | who |
|---|---|---|---|
