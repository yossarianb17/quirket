# Decisions: PDN / plane cavity from the layout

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
