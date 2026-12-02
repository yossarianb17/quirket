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

## History
| date | decision | replaced because | who |
|---|---|---|---|
