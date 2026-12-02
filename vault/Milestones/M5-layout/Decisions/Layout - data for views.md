# Decisions: Layout / data for views

## 2026-12-02: layout results reach viewers as plain JSON from `LayoutReport.to_dict()` and `plane_map`

- **What:** `LayoutReport.to_dict()` (version 1): per signal net, `pin_nodes`, `ties`, `notes`
  and `sections`; each section has `a`, `b`, totals (`length_mm`, `r_ohm`, `l_h`, `c_f`,
  `z0_ohm`, `delay_s`), `nodes` (the circuit nodes along it, a to b, as `TraceNetwork` names
  them) and `segments` in order from a to b (layer, width, x1/y1 at the a end, x2/y2, `mid`
  for arcs, `length_mm`, `z0_ohm`, `delay_s_per_m`, `r_ohm_per_m`; board mm, y down). Power
  nets: pin nodes, reduced resistors, cell count. Nets left out, with the reason.
  `quirket.layout.plane.plane_map(pcb, power_model, pin_volts, h)` gives every plane cell's
  voltage with the pin nodes held at given volts (`cells: [x, y, w, h, V, layer index]`), the
  factorisation cached per board, net, cell size and held pins. Stage D adds `coupling` and
  `findings` lists to the same dict (net pairs and stretches; markers with net, layer, x, y,
  text).
- **Why:** the app thread is drawing layout views (signals along routes, a plane drop map,
  findings markers) and asked for these shapes; one function per need keeps the layout code
  the owner of geometry and the app free of solver details.
- **Evidence:** `tests/test_layout_netlist.py::test_section_paths_run_from_a_to_b`,
  `tests/test_plane.py::test_plane_map_is_linear_along_a_strip`.
- **Who decided:** Claude with the app thread's Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
