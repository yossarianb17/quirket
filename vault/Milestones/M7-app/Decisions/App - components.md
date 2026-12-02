---
milestone: M7-app
topic: one component model for KiCad and Python boards; board arrange modes
confirmed: no
---
# App - components

## 2026-12-02: every board is a list of components of one shape, each with a type

- **What:**
  - `quirket.app.model` gives every board a single `parts` list. The list covers schematic
    parts, a Python board's blocks and the blocks a project's fixtures add. The separate
    `attached` list is gone.
  - Each component has `ref`, `type`, `kind`, `origin` (`schematic` / `code`), `pins`,
    `blocks`, `pcb`, `sch` and `footprint_ref`.
  - **type** (what it is) comes from the block class's own `Block.category` (set on the
    library: `SPnT` switch, `SParams` filter, `_Line` line, ...). If the class has none, the
    class name decides through `TYPES`, then a part-number class name counts as an IC, then the
    reference designator decides. A component that none of these covers is `unknown` (it needs
    a block). **kind** (how it is modelled) is unchanged.
  - **Positions:**
    - A Python board finds its PCB from a `pcb` key or from a parameter naming a .kicad_pcb
      or a folder holding one.
    - A block named after a footprint (`FL1`, or `U201A` for `U201`) takes that footprint's
      position. A fixture with `part = "A1"` takes A1's.
    - Components with no position are placed between the placed components they join, so a
      run of line sections spreads between its ends. Fixtures and groups that hang off one
      placed component sit in a band below the board, grouped by type.
  - **Board view:**
    - Box fill is by type and the outline is by kind.
    - Runs of line sections fold into one box. Clicking it, or "Show each line section",
      unfolds them.
    - An arrange mode with no positions is disabled, and the page has no fallback notes.
    - Off-board groups (a cable and its far end, a plugged-on board) go just outside the board
      edge nearest the connector they plug into. Connectors along one edge keep their groups
      on that edge. Nets a DC source drives (`rails` per board) are drawn as rails, not
      wires.
    - "Show PCB" (on by default in Board position) draws the board's zones, tracks, pads and
      outline behind the blocks, to the same scale (`/api/app/pcb`, `pcb_drawing`). Sam asked
      for it: "a toggle-able image of the PCB behind the blocks to show true position of the
      blocks on the board".
    - Boxes on a footprint are the size of the part's body: its courtyard (F/B.CrtYd), else
      its fab outline, else its pads' copper (rotation included; at least 18 x 12 px). The
      PCB layer draws each courtyard. The pads-only rule made filters look wrong (Sam: "the
      filters look wrong"). A footprint spanning over half the board (a plugged-on
      module) keeps its dashed outline, and its block keeps the usual box.
    - Two-sided boards get a Top / Bottom / Both switch (`pcb_positions` gives side and angle).
      Bottom is seen from below, mirrored, with B.Cu drawn last. Both dashes the bottom-side
      boxes and moves one that lies under a top-side box clear of it, with a dotted line to its
      place. Scale and origin come from both sides, so the views line up. Sam asked: "do we
      have any contingency for boards with backside components" and "can we shape the box to
      the footprint?"
- **Why:**
  - Sam: "kicad and python boards are fundamentally the same thing in the code and behave
    consistently. A component object with no position is okay, we can place things
    dynamically, but a component with no definition of what it is is a problem".
  - Before this, a Python board's blocks were all `fixture`, with one size and colour and no
    position. "Board position" silently fell back to grouping, so the arrange buttons appeared
    to do nothing.
- **Evidence:**
  - `tests/test_app.py`:
    - `test_python_board_blocks_take_their_footprint_positions`
    - `test_app_shows_the_same_rule_as_the_mapping_report`, which checks fixture components
      have a type
    - `test_system_view_data_for_revc_system`
  - Screenshots: `/mnt/project-files/quirket/app_build/arrange/`.
- **Who decided:** Sam set the requirement (quoted above). Design: Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-02: RF snapshots saved with a run stay inside the S-parameter data

- **What:** `Envelope.default_freqs` clips its grid (0.25 to 1.75 times the carrier) to
  `Envelope.data_range()`. That range is where every S-parameter block and every switch-state
  network has data.
- **Why:** the band-switch run on the LNA + SP4T chain crashed while saving, because the grid
  went past the filter data (the demo thread found this).
- **Evidence:** `tests/test_rf_envelope.py::test_saved_snapshots_stay_inside_sparameter_data`.
- **Who decided:** Claude (bug fix), confirmed: no.
- **Supersedes:** none

## 2026-12-02: Every footprint on a Python board's PCB is a component

- **What:** a footprint on a Python board's PCB that no block of its code claims becomes a
  component with origin `pcb`. Holes, fiducials and test points are mechanical (not
  simulated). Everything else is "needs a block", with the note "On the PCB, not in the
  board's code". `model.pcb_only_parts` does this.
- **Why:** Sam asked, about a private RF board's view, "are we missing some components down
  here?" The view drew only the code's blocks, so footprints the code leaves out (power,
  protection, connectors, holes) were missing with no sign.
- **Evidence:**
  - `tests/test_app.py::test_python_board_blocks_take_their_footprint_positions` (the R2 case).
- **Who decided:** Claude, from Sam's question; confirmed: no.
- **Supersedes:** none

## 2026-12-02: A board can be imported from its PCB file alone

- **What:** `[board] pcb = "..."` with `netlist_from_pcb = true` imports the board from its
  `.kicad_pcb` (`kicad_pcb.netlist_from_pcb`). It makes one component per footprint and wires
  it by the pads' nets. Board-only footprints (fiducials, holes) are left out.
- **Why:** a private RF board came with no netlist, and this container has no KiCad 9 to
  export one. In the app it was a hand-written Python model, so its power and logic parts
  never reached the simulation. Sam asked: "I need to understand what parts of this work are
  quirket native and which are you".
- **Validation:** reference is KiCad's own netlist export; tolerance is an exact match of
  parts, values and pin-to-net maps. Rev C: 53 of 53 parts and every pin identical. A private
  board also matched exactly (results in the project's private notes).
- **Limits:** the PCB has no symbol library names or schematic-only fields (MPN). Mapping
  goes by reference, value and the footprint's own properties.
- **Evidence:** `tests/test_kicad_import.py::test_netlist_from_pcb_matches_the_exported_netlist`.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-02: Board gaps become app features, not per-board workarounds

- **What:** the private RF boards are test cases for the app, and for how Claude works with
  it. When a board needs something the app cannot do, the fix goes into Quirket or the app,
  with a test. No more hand-written per-board model files, wrapper modules, "through"
  classes or one-off check scripts.
- **Why:** Sam: "we need to stop doing these obfuscated workarounds: these boards are
  somethign we are using to evaluate teh performance of the app and how you work with the
  app. we should not be prioritizing the board results, we need to prioritize the good design
  of the app".
- **Who decided:** Sam, in his words above.
- **Supersedes:** hand-built per-board model and wrapper files as ways to get a board into
  the app.

## 2026-12-02: "Inside another part's model" is a mapping choice (covered_by)

- **What:** `[blocks] L1 = { covered_by = "U2" }`, also offered as a tab in the app's model
  panel. If the part sits across ground or a supply, it is left out. If it is in series, its
  two nets become one node at the far side of the covering part. The part shows the kind
  "In another part's model". Joining a net that `[layout]` models as copper is refused.
- **Why:** vendor S-parameter files measured on an eval board already include the board's
  bias choke, match and DC block. Before this, a private RF board needed a hand-written
  "through" class. Under Sam's rule (board gaps become
  app features), this replaces it.
- **Validation:** the reference is the S-parameter file itself.
  - Synthetic amplifier board: S between the connectors equals the file to within 1e-12.
  - A private RF board: equals the same parts wired by hand to 1e-12 (results in the
    project's private notes).
- **Evidence:**
  - `tests/test_kicad_import.py::test_parts_covered_by_another_parts_model`
  - `tests/test_kicad_import.py::test_app_maps_a_part_as_covered`
- **Who decided:** Claude, under Sam's rule; confirmed: no.
- **Supersedes:** a private board's hand-written through class (deleted).

## 2026-12-02: S-parameter ports follow the pin-out in the file's header

- **What:** `touchstone.pinout` reads the vendor's port-to-pin line ("PORT-1= PIN 4",
  "PORT 1 - PIN 2"). If `[blocks]` gives no `ports`, the file's pin-out places them, and only
  if the header states none does port k go on pin k. The app's S-parameter panel shows the
  file's range and header, and offers "Use the file's pin-out" (GET `touchstone?file=`).
- **Why:** vendor files often put port 1 on a part's output pin. Before this, getting that
  right needed hand mapping.
- **Validation:** on a private board, leaving out `ports` gives the same S as the hand-wired
  chain (results in the project's private notes). Tests: `tests/test_rf.py::test_touchstone_header_pinout` and the
  pin-out case in `tests/test_kicad_import.py::test_app_maps_a_part_as_covered`.
- **Who decided:** Claude, under Sam's rule; confirmed: no.
- **Supersedes:** port k on pin k as the only default.

## 2026-12-02: Library parts QPC6044, SN74LVC2G17, SN74LVC1G14; 0 ohm links; logic inputs

- **What:**
  - `parts/qorvo.py` adds QPC6044, an SP4T with 2-pin control. Its S comes from the Rev. J
    (May 2022) p. 2 tables, and its truth table and 150 ns switching time from p. 3. Qorvo
    publishes no phase, so the phase is assumed (confirmed: no). With V3 not grounded the part
    is refused.
  - `parts/ti.py` adds SN74LVC2G17 (SCES381O) and SN74LVC1G14 (SCES218AA). TI gives only min
    and max thresholds and tpd, so the model takes the middle of each range at VCC 3 V / 3.3 V
    (confirmed: no).
  - `library.adapt_logic_inputs`: a Schmitt input on a net that only logic drives becomes a
    logic input. The engine keeps analog and digital nets apart, and a logic edge crosses both
    thresholds at once anyway.
  - 0 ohm resistors are links (rule "0 ohm link"). Their two nets become one node, and the
    net higher in the sheet hierarchy keeps its name.
- **Why:** under Sam's rule, parts a private board needed go into the library, citing the
  datasheet, in place of a hand-written board model. 0 ohm jumpers made the solver fail
  ("resistance must be > 0").
- **Validation:**
  - QPC6044 against the datasheet tables: every IL, isolation and return loss within 0.01 dB
    at the six table frequencies, and S passive.
  - Schmitt parts against SCES381O / SCES218AA 5.5: switching voltage of a slow ramp within
    5 mV of the model thresholds, and inverter delay exact.
- **Evidence:**
  - `tests/test_rf.py::test_qpc6044_matches_its_datasheet_tables`
  - `tests/test_kicad_import.py::test_schmitt_parts_switch_at_their_datasheet_thresholds`
  - `tests/test_kicad_import.py::test_zero_ohm_links_join_their_nets`
- **Fixed on the way:** the circuit's error message for a net with both analog and digital
  pins named `LogicOut` / `LogicIn` bridges, which do not exist.
- **Who decided:** Claude, under Sam's rule; confirmed: no.
- **Supersedes:** none

## 2026-12-02: Frequency-domain tests run in a state set by conditions

- **What:** the S-parameter, Verify S-parameters and bit error rate tests take `conditions`
  (`NET=volts`, for example a connector's control pins) and a `settle` time. Each net gets
  an ideal source, and the board runs in time so its logic settles. Each stateful RF block
  (SPnT, RFAmp) keeps its settled state for the analysis (`rf_initial`, which `build` reads).
  With no conditions, switches stay in their power-on state, all throws off.
- **Why:** a switched board in an S-parameter run had every throw off, and the only way to
  set a band was board code.
- **Validation:** reference is QPC6044 Rev. J at 450 MHz, tolerance 0.01 dB. On a synthetic
  board, BAND0/BAND1 drive SN74LVC2G17 buffers into the QPC6044. The selected throw shows the
  0.87 dB insertion loss and a terminated other throw the 66 dB isolation. This found a
  0.05 dB error from interpolating the switch's frequency grid, fixed by putting the table
  frequencies on the grid.
- **Evidence:** `tests/test_app.py::test_sparams_in_a_state_the_conditions_set`.
- **Who decided:** Claude, under Sam's rule; confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | as above | first entries | Sam (requirement), Claude (design), confirmed: no |
| 2026-12-02 | PCB-only footprints listed as components | Sam: "are we missing some components down here?" | Claude, confirmed: no |
| 2026-12-02 | Import from the PCB file when there is no netlist | a private board had none; its hand model left parts out | Claude, confirmed: no |
| 2026-12-02 | Board gaps become app features | Sam: "stop doing these obfuscated workarounds" | Sam |
| 2026-12-02 | covered_by mapping choice | a board needed a hand-written through class | Claude, confirmed: no |
| 2026-12-02 | S-parameter ports from the file's header pin-out | vendor files with reversed ports | Claude, confirmed: no |
| 2026-12-02 | QPC6044 / LVC2G17 / LVC1G14 library parts; 0 ohm links; logic inputs | a board needed them | Claude, confirmed: no |
| 2026-12-02 | Conditions for frequency-domain tests | switches were all off in S-parameter runs | Claude, confirmed: no |
