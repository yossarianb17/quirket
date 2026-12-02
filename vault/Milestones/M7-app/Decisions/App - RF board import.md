---
milestone: M7-app
topic: getting real RF boards into the app natively (mapping choices, library parts, test conditions, copper)
confirmed: no
---
# App - RF board import

Rule (Sam): board gaps become app features with tests, never per-board workaround code.
Private board numbers stay in the project's private notes, not in this public vault.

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

## 2026-12-02: Board copper in S-parameter tests; finding: layout lines have no RF loss

- **What:**
  - S-parameter, verify and BER tests run with the board's `[layout]` copper. A port named
    by a net with modelled copper goes on its connector's pin node.
  - 0 ohm links that touch modelled copper stay apart as a `JUMPER_R` (1 mohm) resistor
    instead of joining nets.
  - `covered_by` refuses to join nets on either side of modelled copper.
  - Fixed on the way: with `[layout]` on, `covered_by` and 0 ohm merges were silently dropped,
    because the split used the unmerged netlist.
- **Finding:** layout sections are R (DC), L and C only. They have no dielectric loss
  (tan d) and no skin effect, so RF paths come out too low in loss. On a private board, path
  S21 came out 0.7 to 1.1 dB better than an earlier cascade that has both losses. Z0 and
  delay agree closely (49.8 vs 49.3 ohm). Another private board's match moved much closer to
  its reference once its copper was in. Numbers are in the project's private notes.
- **Gap:** an S-parameter file with no data at a frequency stops the run. A path that is off
  in a band still needs its filter's data there. A per-part "hold the last point" choice
  would be an explicit option.
- **Evidence:** `tests/test_app.py::test_ports_on_modelled_copper_go_on_the_connector_pin`.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-02: Gaps from the fresh two-board rerun, fixed in the app

- **What:**
  - A bench drive on a net modelled as copper goes on the net's home node (its connector),
    also when no part's pin is there (`Project.copper_nodes`, systems too).
  - A `covered_by` series part whose nets are modelled as copper keeps both nets and joins
    them through the jumper resistance (as 0 ohm links do), so each keeps its copper. The
    refusal is gone for this case.
  - S-parameter, Verify S-parameters and BER tests have the "Board copper" choice; a test
    started with a setting it does not have is refused instead of ignoring it.
  - Marked time 0 is accepted.
  - Outside a part's S-parameter data, the default ("flag") holds the part's edge values and
    marks result points that depend on them (replacing its S by open, short, match or thru
    moves the point by more than 0.5 dB); Verify S-parameters leaves those points out of the
    judgement. "error" keeps the old behaviour. One short file no longer stops a whole chain.
- **Why:** a fresh rerun of two imported boards on `722affb` (details kept privately): the
  copper effect test failed, a covered part blocked copper on its net, the copper setting was
  ignored, and one part's S-parameter data ending below the sweep stopped a whole chain.
- **Validation:** `test_a_bench_drives_a_net_modelled_as_copper` (1e-4 V),
  `test_a_covered_series_part_on_copper_is_a_jumper`,
  `test_sparams_past_a_parts_data_hold_and_flag` (cascade +9 dB to 1e-9 dB where both files
  have data; the two points past 3 GHz flagged and not judged),
  `test_one_bench_walks_through_states_marked_in_its_run` (time 0, unknown setting).
- **Who decided:** Claude, confirmed: no (gaps reported by the demo thread).
- **Supersedes:** none

## 2026-12-02: Results say when the board copper is incomplete; unfilled zones are found on import

- **What:**
  - Import reads zones that have an outline but no fill in the file (`Pcb.unfilled`; not
    keepouts, not zones KiCad filled to nothing). The board panel lists them, and a net left
    in pieces names them as the reason ("fill zones in KiCad and save").
  - Every run on board copper (transient, copper effect, frequency-domain tests, systems by
    board) carries `copper_warnings`: unfilled zones, nets joined ideally where the file does
    not join them, and power nets left as one node. The report shows them ahead of the result.
  - Filling zones with KiCad from the app (headless, after an approval popup that names the
    program) is planned, not built.
- **Why:** a result on incomplete copper should say so, not pass silently. Correction to the
  entry below: the two private boards' zones are all filled; their nets were "in pieces"
  because the graph missed tracks that run across pads and vias (fixed in
  [[Layout - net graph]]). With that fix every net on both boards is one piece.
- **Validation:** `test_zones_the_file_has_not_filled_are_listed` (file contents, exact),
  `test_unfilled_zones_are_shown_and_qualify_copper_results` (app model, run summary, report).
- **Who decided:** Sam approved detecting unfilled zones and filling them with KiCad behind an
  approval popup ("yes let's do that"; "it definitely needs an approval popup"); the details:
  Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-02: Power copper in pieces is left as one node; BER holds data over its band

- **What:**
  - A power net whose copper in the PCB file comes in more than one piece that the netlist
    joins (zones not filled, typically) is not modelled as copper: it stays one node and the
    layout report gives the reason. `PowerModel.resistance` is infinite between pieces
    instead of a singular solve; the copper effect table shows "not joined in copper".
  - BER holds out-of-data parts over its whole channel grid (band plus margin), as the
    S-parameter tests do, and honours "outside = error".
- **Why:** the copper effect with power planes failed with a singular solve on two imported
  boards whose files have mostly unfilled zones; before that failure, the supply drove an
  isolated test point while the parts sat on unjoined pieces, a wrong answer with no error.
  BER failed when a band lay wholly past one part's data.
- **Validation:** `test_power_copper_in_pieces` (2 ohm series, exact; pieces counted),
  `test_sparams_past_a_parts_data_hold_and_flag` (BER wholly past one file's data runs,
  flagged; "error" stops).
- **Who decided:** Claude, confirmed: no. Open: filling zones in the app is not built.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | Board gaps become app features | Sam: "stop doing these obfuscated workarounds" | Sam |
| 2026-12-02 | covered_by mapping choice | a board needed a hand-written through class | Claude, confirmed: no |
| 2026-12-02 | S-parameter ports from the file's header pin-out | vendor files with reversed ports | Claude, confirmed: no |
| 2026-12-02 | QPC6044 / LVC2G17 / LVC1G14 library parts; 0 ohm links; logic inputs | a board needed them | Claude, confirmed: no |
| 2026-12-02 | Frequency-domain tests take `conditions` (NET=volts) and `settle`; stateful RF blocks keep the settled state (QPC6044 gate 0.01 dB) | superseded by test benches ([[App - test benches]]): conditions were a per-test text box, DC only | Claude, confirmed: no |
| 2026-12-02 | Conditions for frequency-domain tests | switches were all off in S-parameter runs | Claude, confirmed: no |
| 2026-12-02 | Board copper in frequency-domain tests; layout lines lack RF loss (finding) | RF boards need copper | Claude, confirmed: no |
