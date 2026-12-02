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
- **Why:** Sam asked, about the SP4T board view, "are we missing some components down here?"
  The view drew only the code's blocks. That left 36 of the 67 footprints out with no sign:
  decoupling, ESD, the LDO, J5, test points and holes. The board's Python model covers only
  the RF path and the sequencer.
- **Evidence:**
  - `tests/test_app.py::test_python_board_blocks_take_their_footprint_positions` (the R2 case).
  - Private screenshot `/mnt/project-files/rf_boards/app_views/sp4t_revD_all_footprints.png`.
- **Who decided:** Claude, from Sam's question; confirmed: no.
- **Supersedes:** none

## 2026-12-02: A board can be imported from its PCB file alone

- **What:** `[board] pcb = "..."` with `netlist_from_pcb = true` imports the board from its
  `.kicad_pcb` (`kicad_pcb.netlist_from_pcb`). It makes one component per footprint and wires
  it by the pads' nets. Board-only footprints (fiducials, holes) are left out.
- **Why:** the SP4T rev D came with no netlist, and this container has no KiCad 9 to export
  one. The SP4T in the app was a hand-written Python model, so its power and logic parts
  never reached the simulation. Sam asked: "I need to understand what parts of this work are
  quirket native and which are you".
- **Validation:** reference is KiCad's own netlist export; tolerance is an exact match of
  parts, values and pin-to-net maps. Rev C: 53 of 53 parts and every pin identical. LNA rev A
  (private): 13 of 13 identical.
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
- **Supersedes:** the hand-built SP4T model (`sp4t_band_select.py`, `sp4t_wrap.py`) and the
  LNA's `in_data.py` as ways to get a board into the app.

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | as above | first entries | Sam (requirement), Claude (design), confirmed: no |
| 2026-12-02 | PCB-only footprints listed as components | Sam: "are we missing some components down here?" | Claude, confirmed: no |
| 2026-12-02 | Import from the PCB file when there is no netlist | SP4T had none; its hand model left parts out | Claude, confirmed: no |
| 2026-12-02 | Board gaps become app features | Sam: "stop doing these obfuscated workarounds" | Sam |
