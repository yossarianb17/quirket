# Decisions: Layout / net graph

## 2026-12-02: connectivity is checked against KiCad's netlist; a crossed pad adds its excess C

- **What:**
  - `quirket.layout.check_connectivity(pcb, netlist)` and `validation/connectivity.py`: every
    net's pads must be one copper piece in the graph and every pad must carry its netlist net.
  - `crossed_pad_shunts`: a pad a track runs across adds (C'(pad width) - C'(track width)) x
    pad length as a shunt at its node in the lumped trace model (the quasi-static short wide
    section; its lower L is left out). A track that ends in a pad adds nothing, as before.
- **Why:** Sam asked whether the crossing join gives good results; the netlist is the
  design's own reference for connectivity, and a pad under a line is a wider, lower-impedance
  stretch, not a bare junction.
- **Validation:** rev C against its KiCad netlist (52 nets with 2+ pads, none split, none on
  another net; the board's DRC reports 0 unconnected pads), exact:
  `test_rev_c_copper_joins_every_net_as_kicad_does`. A private RF board passes the same check
  locally (notes in the private project folder) and fails it without the crossing join.
  Excess C: `test_a_crossed_pad_adds_its_excess_capacitance` (stand-in C', exact). The joint
  against a field solver (openEMS, crossed pad on microstrip) is being run by the RF thread;
  until it reports, the excess-C model is unvalidated for design conclusions.
- **Who decided:** Sam asked for both checks ("let's do that real quick"); the model:
  Claude, confirmed: no
- **Supersedes:** none

## 2026-12-02: a track joins the pads and vias it runs across

- **What:** `build_graph` splits a straight track where it runs across a pad of its net on
  its layer (the point on the track nearest the pad centre lies in the pad) or over a via of
  its net (centre line within the via radius), and joins the pad or via there, as KiCad's
  connectivity does. Arcs still join only at their ends.
- **Why:** a supply track drawn straight over a row of decoupling pads had no end in them,
  so the pads were separate pieces and power nets on two private boards fell apart (wrongly
  blamed on unfilled zones first). With the split every net on both boards is one piece;
  rev C's 83 nets are unchanged (pieces, routed lengths and pad-to-pad paths, exact).
- **Evidence:** `tests/test_layout.py::test_a_track_joins_the_pads_and_vias_it_runs_across`
  (3 pieces without the split).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none (extends the entries below)

## 2026-12-02: a via inside a pad joins that pad

- **What:** `build_graph` also links a via to a pad of its net when they share a copper layer
  and the via's centre lies inside the pad (via-in-pad, no track between them). Rest of the
  2026-12-01 entry below stands.
- **Why:** only track ends were linked to pads, so a via dropped in a pad with its track on the
  other layer left the pad in its own group; the copper model then joined the groups ideally
  and lost the route. Seen on a private RF board as a band loss that the ideal netlist did not
  have; with the link the copper result matches the ideal one to 0.1 dB.
- **Evidence:** `tests/test_layout.py::test_via_in_pad_joins_the_pad` (fails without the link:
  2 groups); app evaluation notes in the private project folder.
- **Who decided:** Claude (proposed by the RF thread), confirmed: no
- **Supersedes:** none (extends the entry below)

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
