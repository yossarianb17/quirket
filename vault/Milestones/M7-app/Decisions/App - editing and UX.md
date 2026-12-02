---
milestone: M7-app
topic: editing from the app, undo, cancel, UX pass
confirmed: no
---
# App - editing and UX

## 2026-12-02: settings are edited in forms or as raw TOML, every edit can be undone, runs can be cancelled

- **What:** Sam asked to "run those suggestions" (cancel, edit supplies and stimulus, undo)
  and to "take a pass from a UX perspective".
  - Settings: `[run]` (stop, reltol, max_step, method, abstol_v, abstol_i) on the Tests step;
    supplies and Python-board parameters in the board's inspector; part parameter overrides
    (`[params.REF]`) in the part's inspector, placeholders showing the block's own value. A
    name the part's blocks do not have is refused (the library would ignore it silently).
    Anything without a form (stimulus, fixtures) is edited as raw quirket.toml in a
    CodeMirror dialog, checked as TOML before saving. Edits that would not build are refused
    and the file is left as it was.
  - Undo and redo: the server keeps each edit's files before and after (up to 100 edits per
    open workspace). Undo refuses when a file has changed since (never overwrites an edit
    made outside the app). Header buttons name the edit; Ctrl+Z / Ctrl+Shift+Z outside text
    fields.
  - Cancel: the run's child process is terminated; the manifest says `cancelled`. While a
    transient runs, the child writes `_progress.json` (simulated time over stop) from the
    engine's accepted steps; the page shows a progress bar, elapsed time and an estimate.
  - UX pass, from walking the app as a first-time user: a start page (recent workspaces,
    examples); step badges and a "Next" bar with the earliest step not done; linking by
    dragging from port to port (same-numbered pins, change it in the panel); unlinked boards
    side by side, a two-port's P1 on the left; Touchstone boards show ports, range and an
    |S21| sparkline; S-parameter ports default to the chain's open ends; tests that cannot
    run on the project are dimmed with the reason; chart hover readouts; short paths; local
    times; the dB axis no longer clips gain above +10 dB.
- **Why:** Sam's request. Undo by file snapshots works for every action the same way
  (forms, raw TOML, block code, imports) and stays correct when the files are also edited by
  hand or by Claude.
- **Evidence:** `tests/test_app.py` (set_table placement and comments, undo / redo / refusal
  after an outside edit, part parameters on rev C with an unknown name refused, raw TOML
  save, cancel with progress, start page, Touchstone summary). The progress hook leaves runs
  unchanged: [[Run 20261202-m7d-recheck]] (app run = CLI run, exact). A two-board RF chain
  kept in project files (not in the repo) was linked by dragging and its S-parameters run
  from the app; they matched a cascade formula computed separately to 1e-9 dB.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-02 | as above | first entry | Claude, confirmed: no |
