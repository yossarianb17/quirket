# Layout - via capacitance

## 2026-12-02: via pad capacitance from an axisymmetric field solve, not the closed form

- **What:** `quirket.layout.via.ViaModel.pad_capacitance` solves the via in (r, z): barrel from
  the top to the bottom copper, a pad of the via's size on every copper layer (KiCad's default,
  unused pads kept), each plane a grounded sheet with the clearance hole measured on the board
  (8 rays to the nearest fill of another net), the stackup's dielectrics, 3 mm of air beyond the
  outer copper, open outer surfaces. Finite volume, graded mesh (5 um at the edges), about
  0.1 s per via geometry, cached per geometry. The whole via counts (a stub included), split
  half to each end of the barrel in the netlist. Johnson and Graham's closed form stays in the
  code for reference only.
- **Why:** gate G4c (stated before the run, [[Layout - stage D plan]]) compared the closed form
  with openEMS on the rev C via (0.3 mm drill, 0.6 mm pads, 1.0 mm clearance in In1 and In2):
  the closed form gave 0.535 pF against 0.384 pF, +39 %, a fail at 20 %. The rev C pads are
  smaller than the clearance holes, so there is no pad-over-plane overlap and the formula's
  premise does not hold; the capacitance is all fringing. The field solve of the same box
  (lids 2 mm, round wall of the cell's area) gives 0.378 pF, -1.7 %. A via moves rev C's
  receiver edges by about 0.26 ns, the largest stage D change, so the value matters.
- **Via inductance:** not gated. A via's loop inductance depends on where its return current
  flows (stitching vias, plane edges), so a box-dependent openEMS loop value is no reference
  for the partial inductance of the closed form. The barrel L stays the Johnson and Graham
  partial inductance (about 1.2 nH for a rev C through via) and is reported as not validated.
  This narrows G4c from "via L and C" to C.
- **Evidence:** `validation/benches/openems_via.py`, `validation/m5d_checks.py g4c`,
  `validation/runs/M5-layout/20261202-m5d-checks/openems_via.json` and `g4c.json` (openEMS mesh
  change 0.4 %, lid change 1.7 %).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** the closed form for pad capacitance in [[Layout - stage D plan]]

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | Pad capacitance from Johnson and Graham's closed form | failed G4c (+39 % against openEMS) | Claude, confirmed: no |
