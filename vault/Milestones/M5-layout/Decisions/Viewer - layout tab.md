# Decisions: Viewer / layout tab

## 2026-12-01: the viewer shows the M5 net graph in a Layout tab and in the board tooltip

- **What:** `ViewerData.board()` carries `layout`: per board net the routed length, length per
  copper layer, via count, pad count and (nets of 2 to 8 pads with no fill) every pin-to-pin
  path; plus P/N pairs (`_P`/`_N` or `+`/`-`) with routed skew and pin-to-pin skew (longest
  pin-to-pin path of each leg). A Layout tab beside Waveforms and Analysis lists the pairs, the
  pin-to-pin tables of the nets in the waveforms, and every routed net by length; hovering
  copper on the board shows the net's routed length and vias. Lengths are geometry only, not
  yet fed to any simulation.
- **Why:** Sam asked to see the new features in the program; the pin-to-pin and routed skews
  differ (termination branches, copper inside pads and vias), which only shows per pin.
- **Evidence:** [[Run 20261201-m5a-checks]] (the lengths shown); `tests/test_layout.py`;
  export `revC_viewer_m5.html` and screenshot in the project files.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
