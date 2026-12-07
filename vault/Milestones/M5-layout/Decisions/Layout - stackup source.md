# Decisions: layout / where the stackup comes from

## 2026-12-07: KiCad's default stackup for a board with none; a stackup file over the board's

- **What:** `Stackup.from_pcb` builds KiCad's default (pcbnew's default list: 35 um copper on
  every layer, 10 um mask er 3.3 both sides, FR4 er 4.5 tan d 0.02 splitting the rest of the
  board thickness, 1.6 mm unless `(general (thickness))` says) when the board file has no
  `(stackup)`, and says so in `Stackup.note`; the layout report carries it as a copper warning
  on every run. `[layout] stackup = "stackup.toml"` (`read_stackup_file`: `[[layer]]` tables
  top first, `name`, `type` copper / dielectric / mask, `t` mm, `er`, `tan_d`; optional
  `mask_fill` and `etch` at the top) replaces the board file's stackup for a project. A track
  on a layer the stackup lacks is an error naming the board, the layer and the stackup's
  copper, not `'F.Cu' is not in list`.
- **Why:** Issue #66 from the PCB trial: boards made by script often have no stackup and
  failed deep in `cross_section`; a project should verify against the stackup the fab
  confirmed, not whatever the PCB file holds. TOML (standard library) rather than YAML: no new
  dependency, and the project file is TOML already.
- **Evidence:** `tests/test_stackup_source.py`: the default's layers and thicknesses, a board
  with no stackup runs and warns, a stackup file changes the trace impedance as its thinner
  dielectric should, bad files and missing layers are clear errors.
- **Not yet:** the viewer's Layout tab reads the board file's own stackup (or the default),
  not the project's file.
- **Who decided:** Sam asked for the issues fixed ("send it"); design Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
