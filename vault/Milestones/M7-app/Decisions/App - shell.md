---
milestone: M7-app
topic: app shell (stages B and C)
confirmed: no
---
# App - shell

## 2026-12-02: the app is one page on the viewer's local server, editing the project's own files

- **What:** `quirket app [FOLDER]` serves `lab.html` (Import, Parts, System, Tests, Results)
  from the viewer server. The page reads `/api/app/model` and changes the project only
  through `/api/app/*` actions (`open`, `add_board`, `remove_board`, `add_link`,
  `remove_link`, `template`, `save_block`, `save_source`, `upload`), all behind the
  viewer's guards (127.0.0.1, Host check, `X-Quirket` header). Actions write plain files:
  `quirket.toml` edited table by table (comments kept, refused if it would not parse or the
  system would not build) and `blocks/*.py` inside the project folder only.
  - Import: a workspace folder holds `[[board]]` tables; boards are added by path (Browse) or
    by dropping files, which are copied to `<workspace>/imports/<folder>/` because browsers
    do not give pages real paths. A `.kicad_pro` without kicad-cli falls back to a `.net`
    exported beside it (or in `build/`).
  - Parts: every part with its rule; a part with no model gets a template block from its pins
    (or an imported .py), saved and mapped in one step.
  - System: zoomable SVG, three levels (system of boards and links; a board's parts placed by
    PCB position, schematic or block type; a part's blocks with their pins). Each signal net
    is drawn as one chain through exactly its parts; supply and ground nets are left out.
    Ports link by hand with a pin map, directly, through twisted pairs or an S-parameter file.
  - Code: CodeMirror 6 bundled into `static/codemirror.js` (MIT, built by
    `tools/codemirror`, no CDN). Library code is read-only; project block files are editable.
- **Why:** Sam's answers in [[App - plan]]: anyone can use it, boards are imported one at a
  time and linked by hand, built-in editor, no AI in the app. Reusing the viewer's server
  keeps one local server and one set of guards; plain files keep Claude and the app on the
  same project.
- **Evidence:** `tests/test_app.py` (guards, import of rev C with A1 flagged, save a block,
  link and unlink, upload confined to imports/, stage B gate: same rule per part as the
  mapping report for all 53 rev C parts, stage C data for `examples/revc_system`).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
