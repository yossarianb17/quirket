# Quirket for agents

Quirket simulates circuit boards at pin level. Every part is a Python block defined at its pins,
a board is a netlist of blocks, and one engine runs digital, analog and RF on one timeline. A
KiCad board and a Python board are the same thing to it.

This guide is what the `guide` tool and the `quirket://guide/start` resource return. The other
topics (`project`, `benches`, `systems`, `tests`, `checks`, `results`, `cli`) are made from
Quirket's own docstrings, so they match the installed code.

## The usual path

1. `describe_project(project)`: the boards, every part and the block (model) it maps to, or the
   flag saying why it has none, supplies, connector ports, test benches. Parts listed under
   `unmapped_without_flag` are a problem to fix before trusting a result.
2. `list_tests(project)`: the tests every project has and the project's own, with settings.
3. `run_test(project, test, settings)`: one run, in its own process, saved in `runs/`.
4. `get_run(project, run_id)`: what the run found. `get_run(..., item=NAME)` gives one table or
   curve in full.
5. `read_result(project=..., run_id=...)`: the saved waveforms of a run that saved a
   `result.qres` (a transient, or a project test that called `t.run()`).

Paths are folders or files on the computer the server runs on. A project is a folder holding a
`quirket.toml`; a workspace is a project whose `quirket.toml` lists several boards.

## Getting a board in

- A KiCad board with a `quirket.toml` beside it: use the folder as `project`.
- A bare KiCad project (`.kicad_pro`, or an exported `.net`): `describe_project` on it shows
  the default mapping. To run it, write a `quirket.toml` (guide topic `project`):
  ```toml
  [board]
  kicad = "my_board.kicad_pro"   # or netlist = "my_board.net"
  pcb = "my_board.kicad_pcb"     # optional: copper, cross-check, board view

  [[supply]]
  name = "V3V3"
  net = "+3V3"
  volts = 3.3

  [run]
  stop = 100e-6
  ```
  Reading a `.kicad_pro` needs KiCad's `kicad-cli`; without it, export a netlist from KiCad
  and point `netlist` at it.
- Several boards together, or a Python board: `import_board(workspace, source)` adds a
  `[[board]]` table to the workspace's `quirket.toml` (made if missing). `source` is a project
  folder, a `.kicad_pro`, a `.net`, a Touchstone `.sNp`, or `file.py:function` /
  `module:function` for a Python board. Join boards with `[[link]]` tables (topic `systems`).
- `check_pcb(project)`: schematic against the `.kicad_pcb`, part by part and pin by pin.

## Giving parts models

A part maps to a block by the rules in Quirket's library (passives by value, ICs by part
number), or by the project's `[blocks]` table, which wins:

```toml
[blocks]
U5 = { part = "AM26C31" }                          # an entry of Quirket's part library
U7 = "blocks/u7.py:MyPart"                         # a block class in the project
FL1 = { touchstone = "fl1.s2p", ports = { "1" = "1", "2" = "3" } }
R29 = "skip"                                       # left out of the simulation
```

A flagged part says why it has no model. Topic `project` lists every `[blocks]` form.
Part parameters cite a data sheet: put the source in a comment beside the value.

## Test benches

A bench is the stimulus and starting state a test runs the board in: what drives which nets
(DC, PWL, clock, bits, UART, I2C, SPI, an RF generator), part settings for the run, and how
long it settles. `[run] bench` names the default; every test takes a `bench` setting. Topic
`benches` has the full syntax.

## Tests

Every project has the built-in tests (`transient`, `layout_effect`, `sparams`, `verify`, and
more: `list_tests` shows them with their settings). A project adds its own as Python functions
in `tests/*.py` whose first argument is `t`:

```python
# tests/power.py
def rail_comes_up(t, net="VCC", volts=3.0):
    """Does the rail reach its voltage?"""
    board = t.run()                       # the board, under the test's bench
    v = board.v(net)
    t.number("Final voltage", v.y[-1], "V")
    t.curve("Rail", {net: v}, x="time (s)", y="V")
    t.check("Reaches its voltage", v.y[-1] >= volts)
```

The function's other arguments are its settings (plain defaults: number, text, True/False).
A test reports numbers, checks, tables, curves and notes; it passes when every check does.
`board.sparams`, `board.dc`, `board.gain_db`, `board.rf` and more cover the frequency domain
(topic `tests`). Write test files with your own file tools, then `list_tests` to see that
Quirket reads them (a file it cannot use carries `error`).

### Design-review checks

Quirket's checks read a run and give a report; `t.report(name, report)` shows its figures,
plots and one pass/fail check (topic `checks` has every argument):

```python
from quirket.phasenoise import PhaseNoise, measure_jitter
from quirket.spectrum import aclr, mask, spectrum

def tx_emissions(t, carrier=10.7e6, bw=3.84e6):
    board = t.run()
    sp = spectrum(board.v("PA_OUT"), z=50, rbw=10e3, start=2e-6)
    t.report("ACLR", aclr(sp, carrier, bw, offsets=[5e6, 10e6], limit_dbc=[-45, -50]))
    t.report("Mask", mask(sp, [(2.5e6, -30), (12.5e6, -60)], carrier=carrier,
                          channel_bw=bw, rbw=100e3))
    t.report("ADC clock", measure_jitter(board.v("ADC_CLK"), max_rms=1e-12))
    xo = PhaseNoise([(1e3, -120), (1e5, -150), (1e7, -160)], f0=100e6)
    t.report("XO jitter", xo.report(12e3, 20e6, max_jitter=0.3e-12))
```

- Phase noise and jitter: `quirket.phasenoise` (profiles, integrated jitter, PLL shaping,
  reciprocal mixing, ADC jitter SNR, TIE measured on a run's clock). A bench clock takes
  `jitter = 1e-12` (s rms) or `phase_noise = [[1e3, -120], ...]` so the run itself carries it.
- ACLR and emission masks: `quirket.spectrum` on any transient waveform or RF envelope.
- Timing and eyes: `quirket.si`; rail impedance: `quirket.pdn.impedance` (with
  `[layout] power = [...]` and `plane_ac = true` it includes the planes' cavity resonances;
  `pdn.plane_resonances(board.circuit, net)` lists them).
- Coupled lines: the `CoupledLines` block (l and c matrices, or `CoupledLines.pair(...)` from
  odd and even impedances) for crosstalk and diff pairs in a transient, AC or S-parameters.

Settings go to `run_test` as `{"name": "value"}`; values are read as the form would read text.
The key of a project test is `tests/FILE.py:FUNCTION`; the function name alone works when it
is unique.

## Runs and their files

Each run is a folder `runs/<YYYYmmdd-HHMMSS>-<test>/` in the project:

| file | what |
|---|---|
| `manifest.json` | the run: `id`, `test`, `title`, `params` (settings), `project`, `quirket` (commit), `started`, `status` (running, done, failed, cancelled, interrupted), `seconds`, `error`, `files`, and what it found |
| `result.qres` | the waveforms of the first board run, when the test ran the board in time |
| `layout.json` | the routed copper the run used, when it used any |
| `run.log` | what the run's process wrote to standard error, when anything |
| other files | written by the test (`t.file(name)`), listed in `files` |

What a project test found is `manifest.json` → `summary`:

- `results`: a list, each with `kind`:
  - `number`: `name`, `value`, `unit`
  - `check`: `name`, `ok`, `detail`
  - `table`: `name`, `columns`, `rows`
  - `curve`: `name`, `x`, `y` (axis labels), `logx`, `logy`, `series` = `{label: [xs, ys]}`
    (at most about 2000 points a line)
  - `note`: `text`
- `pass`: present when the test made checks; true when every check passed
- `bench`: the bench it ran under
- `copper_warnings`, `data_warnings`: what the result depends on that you should know (copper
  left out, S-parameter data used outside its range)

A built-in test's `summary` has fields of its own instead of `results` (for example supply
currents of a transient, `freqs` and `db` of an S-parameter run); `get_run` shortens long
lists of numbers in it to their length, ends and range.

`quirket app` shows the same runs to a person; anything an agent runs shows up there.

## Result files (.qres)

A NumPy `.npz` archive with a JSON block. `read_result` reads it without Python of your own:
voltages by net name, `i:SOURCE` for a supply's current, `d:NET` for a digital net's level
changes, `s:NAME` for extra series (a block's own signals, link EVM). In Python:

```python
from quirket.results import load
r = load("runs/<id>/result.qres")
r.v("OUT").y[-1]; r.i("V5"); r.d("TXD1").events; r.nets()
```

Net names are KiCad's with the leading `/` dropped; in a workspace, `board/NET`.

## The command line

The same work without MCP (`guide` topic `cli`):

```
quirket import BOARD              mapping report
quirket check BOARD               schematic against .kicad_pcb
quirket test PROJECT              list tests; quirket test PROJECT NAME --set k=v runs one
quirket run PROJECT               transient, saved as runs/<name>.qres
quirket view RESULT               waveform viewer
quirket app [FOLDER]              the app
```

Exit status: 0 success, 1 a check failed or a part is unmapped without a flag, 2 bad input.

## Trust

A project can hold Python (blocks, fixtures, tests, Python boards), and Python can do anything
the user can. This server runs a project's own Python only in folders the user has trusted
(`quirket trust FOLDER`, or the app's prompt). A tool that needs it says which folder; ask the
user, do not work around it. Quirket's own blocks and the example boards need no trust.

## Rules worth keeping

- A result is only as good as its models: check `describe_project` for flagged parts and the
  `data_warnings` of a run before drawing a conclusion.
- Board-specific behaviour (stimulus, states, fixtures, checks) belongs in the project
  (`quirket.toml`, `tests/`, `blocks/`), never in Quirket itself.
