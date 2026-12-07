# Decisions: PDN / plane cavity from the layout

## 2026-12-07: Power-net tracks and vias carry their inductance in AC (mounting inductance)

- **What:** With `plane_ac`, `extract_cavity(..., inductance=True)` (the default; `[layout]
  power_inductance = false` keeps the earlier model): each track of the power net carries its
  inductance over the reference plane the 2D solver finds (`plane.track_inductance`: the
  cross-section's L per metre times length; a flat bar's partial self inductance, Grover,
  with no plane), and each via is split into a node per copper layer it crosses, joined by
  its barrel R and L between the layers' mid-planes (`plane.split_vias`; Johnson and Graham).
  Tracks, pads and zones join a via on their own layer. DC and transient keep the DC model.
- **Why:** Issue #65 from the PCB trial: power tracks were resistive and vias ideal, so a
  decap 18.7 mm from a pin looked the same as one 3 mm away. Line inductance from the same
  solver the signal traces use keeps one path for any stackup.
- **Evidence:** `tests/test_pdn_mounting.py`: L at a pin (cap pad shorted) at 1, 3, 10 and
  20 mm of 0.3 mm track over a plane 0.2 mm down is linear in distance, +1.0 % from
  Hammerstad and Jensen's microstrip in air (3 % stated); the assembled R-L network in ngspice
  AC within 1e-6; a via's barrel adds to the loop.
- **Not yet:** the via barrel L is Johnson and Graham's closed form, not gated against a field
  solve (an openEMS via-loop bench would do it); mutual inductance between a pair of power
  vias or between a power track and its neighbours; current crowding in the pad.
- **Who decided:** Sam asked for the issues fixed ("send it"); design Claude, confirmed: no.
- **Supersedes:** none (adds to the entry below; its "not yet" on via barrel L is closed
  except for the gate)

## 2026-12-05: Power planes as cavities in AC, from the DC plane grid

- **What:** `quirket.layout.cavity`: the DC grid of a power net (`plane._assemble`, now
  keeping its edges) gains a capacitance per cell to the nearest `ref_net` plane above or
  below (`eps0 A / sum t/er`, tan d weighted), the parallel-plate inductance `mu0 d` per
  square on each plane link, and both planes' surface impedance `rho k coth(k t)` (DC sheet
  resistance into skin effect). `PlaneCavity.y(f)` reduces to the pin nodes per frequency
  (sparse LU, cached), `z`, `z_port`, `resonances()` (generalized eigenproblem of the grid),
  `spice_grid`. `PlaneElement`: DC model's conductances in DC and transient, plus the cavity
  less its own DC part in AC. `[layout] plane_ac = true`, `plane_ref` (GND), `plane_ac_cell`
  (1 mm); `pdn.plane_resonances(circuit, net)`.
- **Why:** Gap 5 second part ([[PDN - impedance]] "not yet"): a decap bank that passes as a
  lumped model fails at the plane's resonance, and decaps far from a load see the plane's
  spreading inductance. Building on the DC grid keeps one geometry path for any board shape
  (cut-outs, slanted edges). Alternatives: closed-form cavity sums (rectangles only), a field
  solver (heavy, no reference in the repo).
- **Evidence:** `tests/test_plane_cavity.py`, a 40 x 30 mm pair 0.2 mm apart: five lowest
  modes within 0.5 % of the closed form (0.5 mm grid; 0.4-0.8 % at 1 mm); impedance against
  the cavity model (double mode sum with port widths) 0.3 dB to 300 MHz, the self-impedance
  null 1.5 % in frequency (3 % stated), the transfer impedance's peaks 1 % and 1.5 dB; the same
  grid in ngspice 42 AC within 1e-4; DC network equal to the DC model (1e-9); `pdn.impedance`
  with the plane equals the cavity two-port with its loads (1e-6) and the lumped answer plus
  plane capacitance at low frequency (1 %); a project with `plane_ac` builds and runs.
- **Not yet:** via barrel inductance of power vias, planes on several layer pairs coupled
  through vias as one cavity (each net is its own grid over its nearest reference), radiation
  and edge-termination loss, the plane in a transient (the DC network there).
- **Who decided:** Sam asked for the gap closed; design Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
