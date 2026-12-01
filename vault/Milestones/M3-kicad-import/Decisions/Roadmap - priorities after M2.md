---
## 2026-12-01: after M2, KiCad import (M3) first, then the linked waveform and board viewer (M4), then layout-aware simulation (M5), then the RF bridge

- **What:** M3 KiCad import into the board toolchain; M4 waveform viewer linked to a board view;
  M5 layout-aware simulation from PCB geometry; RF bridge (old Phase 3) after M5. M4's waveform
  side may start alongside M3 on existing results; its board side waits for M3's PCB reader.
- **Why:** Sam asked to prioritize KiCad import and said he is interested in a waveform viewer
  linked to a board view. Placing M5 and the RF bridge after them is Claude's proposal.
- **Evidence:** Sam's message of 2026-12-01 (quoted in [[M3-kicad-import]] and [[M4-viewer]]);
  plan doc https://claude.ai/artifact/TdWW9EoimythpyouapYYUC.
- **Who decided:** Sam, "I'd like to prioritize import from kicad" (M3 first); M4 as the next
  milestone, M5 and the RF bridge order: Claude, confirmed: no
- **Supersedes:** scope doc order (Phase 3 RF bridge, Phase 4 library + release)

## History
| date | decision | replaced because | who |
|---|---|---|---|
