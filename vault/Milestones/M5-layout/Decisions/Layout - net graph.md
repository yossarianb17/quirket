# Decisions: Layout / net graph

## 2026-12-01: one copper graph per net, with zero-length links where copper overlaps

- **What:** `quirket.layout.build_graph(pcb, net)` makes a `NetGraph`: nodes are pads (`U1.2`),
  vias (one node spanning their copper layers), zone islands and junctions (track ends merged
  within 1e-3 mm, straight tracks split where another end lands on them). Edges are `Segment`s
  (layer, width, length, ends; arcs keep their mid point) plus zero-length links where a track
  end lies inside a pad or via, or a pad, via or junction touches a fill island. A pad or via
  touches a fill when its centre is inside it or a fill vertex lies within 0.01 mm of its
  copper (thermal spokes end on the pad edge while the fill leaves a hole round the pad).
  `routed_length` sums all track; `path_length(a, b)` is the shortest route between nodes.
  Via barrel length waits for stage D.
- **Why:** stage C needs pad-to-pad structure, not just per-net totals, to split a net per pin
  and place sections; stage B and M6-D need per-segment layer and width. Copper inside a pad or
  via is real track but not on the current path, so totals and paths are kept apart.
- **Evidence:** [[Run 20261201-m5a-checks]]; `tests/test_layout.py`. Found on the way: rev C
  +5V reaches the Mega header pins only through In2 thermal spokes (a centre-only test split it
  into 3 groups); pad-to-pad path skews differ from routed skews by up to 2.1 mm (RX1, the
  termination branch) and 0.7 mm on TX pairs (track inside via and pad copper).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
