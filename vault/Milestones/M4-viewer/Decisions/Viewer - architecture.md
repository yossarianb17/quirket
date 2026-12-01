---
## 2026-12-01: local browser viewer served by Python's standard library, canvas drawing, `.qres` results

- **What:** `quirket view RUN.qres [--pcb BOARD.kicad_pcb]` starts a local server
  (`http.server`, 127.0.0.1 only) and opens a single page (`src/quirket/viewer/static`, plain JS
  and canvas, no framework, no CDN). Endpoints: `/api/info`, `/api/wave` (raw samples, or
  per-pixel min/max when denser than the screen, so spikes survive), `/api/values` (all nets at
  one time), `/api/board`. Board nets link to simulation nets by name (`net_name`, leading `/`
  dropped). Adding a net colours its copper; clicking copper adds its net; "Board voltage at
  cursor" colours every net blue-to-red at cursor A; Play sweeps the cursor. `quirket view
  --html OUT` writes the same page as one file with the run embedded (float64, gzip), answering
  the four requests in the browser; checked against the server on 463 requests over every rev C
  net (worst difference 4.7e-7 V, the server's 6-decimal rounding of `/api/values`).
- **Controls (Sam's review, 2026-12-01):** an overview strip of the whole run (drag the box to
  move, its edges to resize, elsewhere to pick a range), drag to pan, drag on the time ruler or
  ctrl-drag to zoom to a range, draggable cursors, splitters between panes, drag a row's edge to
  resize it, net list grouped by category (on the board, off the board, currents) then name
  stem, a colour picker per signal. An Analysis tab gives generic views of one signal, or one
  minus another, over the visible window, the cursors or the whole run: eye diagram (bit time
  found from threshold crossings, or typed), time-weighted histogram, spectrum (Hann window) and
  XY. All resample the raw samples on a uniform grid, so solver step sizes do not bias them.
- **Board colouring (Sam, 2026-12-01):** a mode menu: signal colours, voltage at cursor A on
  all nets, or voltage at cursor A on the selected nets only; "Only selected nets" hides the
  other nets' copper (their pads stay as faint outlines). The voltage scale is fixed by the
  whole-run min/max of the nets being coloured (`vmin`/`vmax` in `/api/info`), so a colour means
  the same voltage at every cursor position and during Play. Selected nets get a live value
  label on the board.
- **Projects and labels (Sam, 2026-12-01):** the app has a project field. It opens a folder with
  a `quirket.toml` (or the KiCad subfolder beside one), a `.toml` or a `.qres`; projects run on
  a background thread, save to `<project>/runs/`, and the page reloads keeping the open
  signals. `POST /api/load` needs an `X-Quirket` header so other web pages cannot trigger runs.
  The saved single-file page cannot run projects and says so. A Browse button lists folders through
  `GET /api/ls` (same header guard; the browser alone cannot give a page real file paths),
  marking projects and results, with drive buttons on Windows. Board value labels can be dragged
  (offset per net, kept in the browser; double-click resets). Digital nets are coloured by logic
  level (low, high, Z, X) with their own key, not on the voltage scale.
- **Security review before going public (2026-12-01):** names from design files are escaped
  before any HTML; the server serves only `index.html`, `app.js` and `style.css` by name (a
  Windows `..\\` path could read other files before); every `/api/` request needs Host
  127.0.0.1 or localhost (DNS rebinding); load and folder listing also need the `X-Quirket`
  header; the exported page escapes `<` in its embedded data. `.qres` loads with
  `np.load` (no pickle); CI has read-only permissions.
- **Why:** no install beyond Quirket, works offline, shareable later as a static export; canvas
  keeps redraws in a few ms on the rev C board.
- **Evidence:** [[Run 20261201-m4-checks]] on the real rev C: every pad of each of 52 nets drawn
  in its row colour and no other pad, values exact, redraws a few ms.
- **Who decided:** Claude, confirmed: no (board from the PCB file: Sam, [[Board view - geometry source]])
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | added the self-contained HTML export | Sam asked to view a run without installing | Claude |
| 2026-12-01 | added the controls and the Analysis tab above | Sam's review of the first page | Claude |
| 2026-12-01 | board colour modes and only-selected view | voltage colouring was hidden by selection colours | Claude |
| 2026-12-01 | project field, movable labels, digital level colours | Sam's review | Claude |
