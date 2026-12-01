---
## 2026-12-01: the board view draws from the KiCad PCB file; a Gerber X2 reader comes later

- **What:** M4's board view reads `.kicad_pcb` (footprints, pads, tracks, arcs, vias, zones,
  layers, net names) through `quirket.io.kicad_pcb`. A Gerber X2 reader (net attributes on)
  for boards from other CAD tools is added after the board view works.
- **Why:** plain Gerbers carry no net names, so they cannot say which copper belongs to a net;
  X2 can, but loses parts and pins. The PCB file has all of it, and M5 needs its geometry.
  Alternatives: Gerber X2 only; both from the start (slower to ship).
- **Evidence:** plan doc https://claude.ai/artifact/TdWW9EoimythpyouapYYUC; decision card in the
  project thread, 2026-12-01.
- **Who decided:** Sam, chose "KiCad PCB file, Gerber X2 later" on the decision card
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
