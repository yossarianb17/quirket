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

## History
| date | decision | replaced because | who |
|---|---|---|---|
