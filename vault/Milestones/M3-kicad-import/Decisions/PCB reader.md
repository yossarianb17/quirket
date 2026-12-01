---
## 2026-12-01: own `.kicad_pcb` reader, checked pad by pad against KiCad's Gerber X2 output

- **What:** `quirket.io.kicad_pcb.read_pcb` parses layers, stackup, nets, footprints (KiCad 7
  `fp_text` and KiCad 8 `property` references), pads in board coordinates (footprint rotation,
  drill offset moves the copper centre `cx, cy`), tracks, arcs, vias, filled zones and the
  Edge.Cuts outline. `crosscheck(netlist, pcb)` compares schematic pins with board pads: missing
  and extra footprints, pin net mismatches (by connectivity vote, plus name for named nets),
  missing pads, and board nets that join several schematic nets.
- **Why:** M4's board view (Sam chose the PCB file, [[Board view - geometry source]]) and M5's
  trace geometry both need it; KiCad's Python API is not installable from pip, and its IPC API
  needs a running KiCad 9.
- **Evidence:** `validation/benches/pcb_vs_gerber.py`; [[Run 20261201-m3-checks]]: every pad KiCad
  flashes on 13 demo boards found at the same ref, pin and net, worst error under 1e-6 mm.
  Lesson found on the way: pad copper is centred on anchor + drill offset, not on the anchor.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
