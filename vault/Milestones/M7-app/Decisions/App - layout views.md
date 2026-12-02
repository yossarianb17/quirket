---
milestone: M7-app
topic: stage H, layout views in the app
confirmed: no
---
# App - layout views

## 2026-12-02: the board view shows the copper's numbers, routes and planes; runs take board copper

- **What:** Sam approved the layout views once M5 stage C was on main ("lets queue all these
  tasks").
  - **Board before a run:** a board's "Open the board layout" button, or a part's "Show U1 on
    the board", opens the viewer on the `.kicad_pcb` alone (`/api/load` with `board: true`,
    `quirket.viewer.layoutview.EmptyResult`). The part is outlined and zoomed to.
  - **Trace map:** Board → Trace impedance (Z0) / delay per mm / resistance per mm colours
    every track from `line_params` on its cross-section. Hovering a track shows its kind,
    planes, Z0, delay, εeff, R per mm and the totals for that track. The map is solved on a
    thread with progress and shares the project's line cache (`runs/layout_lines.json`) with
    `[layout]` runs. Rev C takes about 5 minutes the first time, then it is instant. The
    colour scale runs from the 2nd to the 98th percentile, with ≤ / ≥ marks at the ends.
  - **Board copper in runs:** the Transient test takes Board copper (as quirket.toml says /
    off / signal traces / traces and power planes). That maps to `layout_override` and is for
    single-board projects only. The run saves `layout.json` (`LayoutReport.to_dict()`, from
    the M5 thread).
  - **Board copper effect test:** runs ideal wires and copper, then reports per pin the
    largest |dV| and the difference left after a slide of the net's trace delay. It also
    gives the supply drop at each power pin, with a chart of the worst pin. Both result files
    are kept.
  - **Signals along the routes:** colours each piece of track by the voltage at its place on
    the line at cursor A, linear between the section's cell nodes. Each pad shows its own
    node. The view follows the cursor and Play.
  - **Plane voltage drop:** `/api/plane` calls `quirket.layout.plane.plane_map` with every
    power pin held at its voltage at cursor A, on a grid of about span / 250 (0.2 to 1 mm).
    Cells are coloured from least to most drop below the net's own node. Hovering a cell
    gives its voltage and drop.
  - The cell nodes (`NET~...`) and trace or plane currents are listed only when searched for.
  - Return-path findings from layout.json (M5 stage D: no reference, plane gap, reference
    change without a stitching via) are drawn as markers when "Findings (n)" is ticked, with
    the text on hover. Via barrel sections draw as dots on the route.
- **Why:**
  - The views draw numbers that validated code already makes, so the app adds no new physics.
  - The data formats were agreed with the M5 thread ([[Layout - data for views]]).
  - Putting the views in the viewer's board tab reuses its zoom, layers, cursor and hover.
- **Evidence:**
  - [[Run 20261202-m7h-checks]] fails H2 and H3 as written.
  - [[Run 20261202-m7h-checks2]] adds H2b and H3b.
  - `tests/test_app.py`: board copper in a run and its effect; board view and trace map on
    the mini board.
- **Who decided:** Sam approved the work ("lets queue all these tasks"). Design: Claude,
  confirmed: no.
- **Supersedes:** none

## 2026-12-02: H2 and H3 failed as written; H2b and H3b proposed

- **What:** two of the stage H checks were stated too tightly and fail as written. The
  replacement rows are run beside them.
  - **H2 (failed):** consecutive segments meet within 1e-3 mm. One join on rev C (TX2_N, B.Cu
    to F.Cu) is 0.254 mm apart, with both ends on the same via. The layout step treats
    overlapping copper as one node, so the view draws each segment where it really is. H2b
    allows a join only inside one via or pad of the net.
  - **H3 (failed):** cells in a square around each held pin's pad equal the pin's voltage
    within 1e-6 V. The worst case was 1.6 mV, from cells under SMD pads on the inner plane,
    which are not that pad's copper, and from cells past a round pad's edge. H3b uses the
    plane solver's own pad test on the pad's layers. On the first run's data that gave 0 V on
    2 pads.
- **Why:** the views were correct and the selections in the checks were wrong. Both rows stay
  in the run notes.
- **Evidence:** [[Run 20261202-m7h-checks]], [[Run 20261202-m7h-checks2]]
- **Who decided:** proposed by Claude; Sam accepted H2b and H3b on the decision card
  ("Accept H2b and H3b", 2026-12-02).
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | as above | first entries | Sam (approved the work), Claude (design, H2b/H3b), confirmed: no |
