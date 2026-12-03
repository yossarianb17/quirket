---
milestone: M7-app
topic: tests and results (stage D)
confirmed: no
---
# App - tests and results

## 2026-12-02: each app run is its own process, saved in runs/<id>/ with a manifest

- **What:** The Tests step offers `transient` (the project as `quirket run` runs it, stop
  from `[run]` or typed in) and `sparams` (S-parameters between nets typed in, sweep blank
  = the S-parameter files' data range). Each run is a separate `python -m quirket.app.runs`
  process writing `<project>/runs/<id>/` with `manifest.json` (test, params, project,
  Quirket commit with `+dirty` when `src/` has local changes, start time, seconds, status,
  summary, files) and its outputs (`result.qres`, `sparams.sNp`). The Results step lists
  runs from the manifests, shows the summary (supply currents, UART bytes; or an S-parameter
  chart), and opens a transient in the existing viewer inside the page (`/api/load`), which
  now maps a system board's PCB nets to its `<board>/` nets.
- **Why:** A run in the app's own process came out 3.9e-16 A different from `quirket run`
  on one source current (`#i:V5`), while fresh-process runs are bit-identical; what the
  process had imported first changed the order of floating-point sums. A child process
  makes the app run the CLI run exactly, and keeps the page responsive during long runs.
  Manifests on disk let runs started elsewhere show up too.
- **Evidence:** [[Run 20261202-m7d-checks]] (`validation/m7d_checks.py`: same time axis,
  every column identical, manifest complete). Scratch run before the change: D2 FAIL at
  3.9e-16 (not kept). `tests/test_app.py::test_tests_step_runs_and_lists_results`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: a run reports to the app over a pipe; its folder is written at the start and the end

- **What:**
  - The run process sends one JSON line per message on its standard output: progress while a
    transient runs, then one result. Its own prints go to standard error, kept as `run.log`.
  - The app holds a running run in memory. It alone writes `manifest.json`, at the start and at
    the end (`app/store.py`: written whole, flushed, retried while another program has it open).
  - `_progress.json` and `_result.json` are gone. Progress comes from a hook the engine calls
    (`core/progress.py`), not from a replaced `Engine.run`. A watcher that fails is dropped.
  - The end status is shown only after its manifest is saved. If saving fails, the app still
    shows how the run ended and says the save failed.
  - A block's source path in the model always uses `/`. A file on another drive than the
    project is written with its full path (`quirket/paths.py`; found by the Windows CI job).
- **Why:** two processes shared small files that one rewrote while the other read them. Windows
  refuses that: 1 of 20 rev C runs failed on `_progress.json`, and a test run stayed "running".
  Considered: retrying the file access (hides the sharing), a socket (a port to guard, nothing
  gained for one child), SQLite (a database for a few live numbers).
- **Validation:** on Windows `pytest` gives 203 passed, 9 skipped (no ngspice or kicad-cli), and
  30 of 30 rev C runs through the app end done while polled ten times a second.
  New tests: a held manifest, a save that is refused, retried replacement, stray prints. CI now
  runs the tests on Windows as well.
- **Who decided:** Sam ("yes we need these fixes ... is there a more responsible architecture");
  design: Claude, confirmed: no.
- **Supersedes:** progress and result files of the stage D run library.

## History
| date | decision | replaced because | who |
|---|---|---|---|
