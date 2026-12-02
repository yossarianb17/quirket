---
area: modeling
learned: 2026-12-02
milestone: M7-app
---
# Blocks that name nodes must follow a board prefix

## What happened
In a system of boards, each board's blocks had their pin nets prefixed (`lna/`), but board
copper blocks have no pins: they build on node names they were handed (`LIM_OUT@U1.4`). Those
stayed unprefixed, so the copper floated away from the parts. With copper on both boards the
solve was singular; with copper on one board the run finished with a wrong answer and no error.
Two boards with the same net names would also have shared copper nodes.

## Why it matters elsewhere
Any block that builds on node names rather than pins (copper, reduced networks, a future
block of the same kind) breaks the same way when a circuit is nested in another.

## Do this
- Rename nodes where elements are built (the `Builder`), not only in `_nets`: a block moved
  under a prefix gets `_node_prefix`, and every node it names itself takes the prefix.
- Test nesting with two copies of the same board, checked against the board alone.

## Evidence
- `tests/test_layout_netlist.py::test_board_copper_in_a_system_of_boards` (fails before the
  fix, passes after; each copy matches the board alone to 1e-6 V).
