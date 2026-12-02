# Decisions: Layout / power nets

## 2026-12-02: a power net is its DC resistance between pins: plane grid with cut faces, reduced exactly

- **What:** `quirket.layout.plane.extract_power`, turned on by `[layout] power = [...]` (names,
  patterns or `"all"`: supply nets and nets with a zone, never GND), cell size `plane_cell`
  (default 0.1 mm). Each filled zone island is a grid fitted to its bounding box; each face
  between neighbouring cells conducts t / rho times the part of the face inside the fill (8
  samples), so slanted edges are not staircases. A pad or via ties the cells whose centres lie in
  its copper (the nearest cell if none), and those cells' links outward count half length (the
  copper edge lies about half a cell out). Tracks are rho L / (w t). Vias are ideal joins for now
  (barrel R and L in stage D). The network is Kron-reduced to the pins: resistors between every
  pair of pin nodes, exact at DC however fine the grid. Digital pins strapped to the rail keep
  the bare net (tied as before); a power net's pin nodes count as rails for ties and pulls.
- **Why:** voltage drop to each VCC pin is what the plane does at board scale; DC resistance is
  the part that needs no new element, and reduction keeps the circuit small (rev C +5V: 33
  pins, 410 resistors, from 200 k cells). Plane inductance and decoupling loops are stage D
  material. Alternatives: a coarse grid in the circuit (thousands of nodes per step); closed
  forms (no general plane shapes).
- **Gate (tolerance from the milestone plan, 1 %; test geometry and the cut-face and half-link
  rules settled by exploratory runs before the gate run):** G3a: 20 mm x 2 mm strip, pad across
  each end, at 0, 30 and 45 degrees, cells W/20 and W/40, within 1 % of rho L / (w t). Without
  cut faces the 30 and 45 degree strips were off by up to 5 % and did not converge steadily.
  G3b: rev C +5V, each pin's resistance to the supply entry changes at most 1 % from 0.1 mm to
  0.05 mm cells.
- **Evidence:** `tests/test_plane.py`; [[Run 20261202-m5c-checks]]: strips within 0.45 %, rev C +5V pins change at most 0.34 % from 0.1 to 0.05 mm cells; worst VCC pin (U2.16) 15.3 mohm from the header, 5.3 mV lowest during traffic.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
