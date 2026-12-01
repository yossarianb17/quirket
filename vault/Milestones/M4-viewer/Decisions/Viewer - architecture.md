---
## 2026-12-01: local browser viewer served by Python's standard library, canvas drawing, `.qres` results

- **What:** `quirket view RUN.qres [--pcb BOARD.kicad_pcb]` starts a local server
  (`http.server`, 127.0.0.1 only) and opens a single page (`src/quirket/viewer/static`, plain JS
  and canvas, no framework, no CDN). Endpoints: `/api/info`, `/api/wave` (raw samples, or
  per-pixel min/max when denser than the screen, so spikes survive), `/api/values` (all nets at
  one time), `/api/board`. Board nets link to simulation nets by name (`net_name`, leading `/`
  dropped). Adding a net colours its copper; clicking copper adds its net; "Board voltage at
  cursor" colours every net blue-to-red at cursor A; Play sweeps the cursor.
- **Why:** no install beyond Quirket, works offline, shareable later as a static export; canvas
  keeps redraws in a few ms on the rev C board.
- **Evidence:** [[Run 20261201-m4-checks]] on the real rev C: every pad of each of 52 nets drawn
  in its row colour and no other pad, values exact, redraws a few ms.
- **Who decided:** Claude, confirmed: no (board from the PCB file: Sam, [[Board view - geometry source]])
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
