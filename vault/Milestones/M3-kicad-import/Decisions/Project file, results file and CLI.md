---
## 2026-12-01: `quirket.toml` beside the KiCad project, `.qres` result files, `quirket` command line

- **What:** `quirket.toml` (read by `quirket.project.load`) names the board source (`kicad =` or
  `netlist =`, optional `pcb =`), supplies (`[[supply]]`), part parameter overrides
  (`[params.<ref>]`), MCU stimulus (`[stimulus.<ref>]`, type `uart_prbs`), connector fixtures
  (`[[fixture]]`, type `rs422_far_end`) and the run (`stop`, `record`). Results save to one
  `.qres` file (`quirket.results`, npz: time, analog columns, digital level changes, block pin
  nets, metadata) and load back with the same `v()/i()/d()` accessors. Command line:
  `quirket import`, `quirket check`, `quirket run` with CI-friendly exit codes; a workflow to
  copy into board repositories is in `examples/ci/quirket-board.yml`.
- **Why:** the schematic cannot say what plugs into a connector or what the firmware sends; a
  file next to the design keeps that with the board, under version control, with no Python. A
  saved result lets the viewer (M4) and CI artifacts work without re-simulating.
- **Evidence:** `boards/rs422_uart_revC/quirket.toml` reproduces the M2 Python board exactly
  (`tests/test_kicad_import.py::test_project_toml_reproduces_m2_board`; same V5 traffic
  current to the last digit in a manual check).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** rev C's far-end fixture in Python (`boards/rs422_revc.add_far_end`, kept for the
  M2 gate script)

## History
| date | decision | replaced because | who |
|---|---|---|---|
