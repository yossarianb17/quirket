# Decisions: App / system of boards

## 2026-12-01: boards are blocks that contain blocks; [[board]] and [[link]] tables join them

- **What:**
  - A `quirket.toml` with `[[board]]` tables (instead of one `[board]`) is a system
    (`quirket.system.System`; `quirket.project.load` returns one). A board is a Quirket project
    (optionally keeping only some fixture types), a bare KiCad board, a Python board
    (`module:function(circuit, **params) -> ports`) or a Touchstone file.
  - Each board is built on its own; its block and net names get the prefix `<board>/`.
    Ground nets (`GND`, `0`) are shared by all boards; supplies stay per board unless linked.
  - Ports: a KiCad board's connectors (parts the mapping rules call connectors, pin number ->
    net), what a Python board returns, or `P1..Pn` of a Touchstone file.
  - `[[link]]` joins two ports pin by pin: by the same pin number unless `pins` maps them;
    directly (nets merged, the `from` side names the net), or `via` a block per pin pair
    (`block = "TwistedPair", pairs = [[p, n], ...]` plus its parameters) or a Touchstone
    two-port per pin. Unmatched pins are left open and listed.
  - The circuit carries `hierarchy` (boards with kind, source, blocks, ports; links with pins,
    unmatched pins, via, blocks); `quirket.results.save` stores it in the `.qres` info, for the
    app's System view.
  - Stop time `auto` is the longest of the boards' own auto stop times.
- **Why:** Sam: "the user would likely import boards one at a time and then connect
  manually". The front-end BER test chained two boards inside a script, so the viewer never
  saw the first board. Flattening into one circuit keeps the solver and results unchanged.
- **Evidence:** [[Run 20261202-m7a-checks]]; `tests/test_system.py`; `examples/revc_system`.
- **Who decided:** Sam asked for manual board linking; design: Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-02: the transient view shows every board of a system on one timeline

- **What:** a system run saves each board's copper under its name (`layout.json` `boards`) and
  the links' joins (`hierarchy.alias`, board/NODE -> the run's node). The viewer opens one view
  per board with a PCB (`ViewerData.sub`, `?b=` on board, routes, plane, trace map); node and
  net names become the run's, so a linked net is one signal on both boards. The page shows one
  pane per board side by side, any number of boards, on cursor A and one colour scale; each
  pane zooms and pans on its own.
- **Why:** Sam asked to see both boards in the transient view ("yes do that"); general for N
  boards.
- **Validation:** `test_a_system_run_shows_every_board_on_one_timeline` (node names of every
  board's copper are the run's, per-board API, link mapping; exact).
- **Who decided:** Sam chose side by side for N boards; the mechanism: Claude, confirmed: no
- **Supersedes:** none

## 2026-12-02: board copper works inside a system of boards

- **What:** a board's blocks moved into a system get `_node_prefix` (`board/`); the circuit's
  `Builder` puts that prefix on every node a block names itself (not its pins' nets, which
  are already prefixed, and not ground). Board copper ([layout] in a board's own project) now
  stays on its board's nodes.
- **Why:** copper blocks build on pin node names, which kept no prefix: copper floated, the
  solve went singular, or with copper on one board only, a wrong answer with no error. Found
  by the two-board rerun on main `722affb`.
- **Validation:** two copies of a board with [layout] and the same net names; every element
  node is on its own board; each copy matches the board alone, 1e-6 V
  (`tests/test_layout_netlist.py::test_board_copper_in_a_system_of_boards`).
- **Who decided:** Claude, confirmed: no. Lesson: [[Blocks that name nodes must follow a board prefix]].
- **Supersedes:** none

## 2026-12-02: RF tests and board copper choice on a system of boards

- **What:**
  - `Project.port_node` / `System.port_node`: a test port `board/NET` goes on that board's
    copper node (its connector pin where the net's copper is modelled), in the system's names
    after the links' joins; `copper_nets()` lists `board/NET` for every board.
  - A board's connector ports (what links join) use the connector pad's own node where the
    net's copper is modelled (`Project.pin_node`), so a link attaches at the pad.
  - Nodes a block names itself follow the links' joins too: `Builder._n` applies the
    circuit's `node_alias` (`uf.find` in a system) after the board prefix.
  - The Board copper choice (project / off / traces / traces+power) works on a system: it
    applies to every project board (boards without a PCB file keep none).
- **Why:** a second two-board rerun on `2fbf671`: S-parameter and BER tests on linked boards
  with copper failed ("no net"), the copper choice was refused on a system, and copper on a
  linked port net could split from the other board.
- **Validation:** `test_rf_tests_on_linked_boards_with_copper` (each board's S11 equals the
  board alone to 1e-9; copper off gives R1 || R2 against 50 ohm to 1e-9),
  `test_nodes_a_block_names_follow_the_links_joins`; the earlier node-prefix test now really
  inspects element nodes.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-03: Lesson: the viewer's clicks are covered by a browser test

- **What:** `tests/test_viewer_browser.py` drives the transient viewer in Chromium (Playwright)
  on a two-board system run: clicks on the waveforms place cursor A, shift-click cursor B, a
  drag ends cleanly, and each board pane takes clicks, with no page errors. CI installs
  Chromium and sets `QUIRKET_BROWSER_TESTS=1` so the test cannot skip there.
- **Why:** the multi-board change (#31) put a board-pane call, `on()`, in the waveform click
  handler, where it is not defined; every waveform click threw, so the cursors could not be
  placed. Unit tests could not see it; Sam's local test did. The test fails on #31's code
  and passes on the fix.
- **Evidence:** `tests/test_viewer_browser.py`.
- **Who decided:** Sam's local test found it; the coordinator asked for the fix and test.
  Test design: Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
