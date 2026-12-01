# Decisions: pin API

## 2026-12-01: Adopt pin API sketch v0.1 as the phase 1 baseline

- **What:** [[Pin API sketch]] v0.1 is the interface phase 1 builds: blocks with pins as class
  attributes (`Analog`, `Digital`, `RF` later), `Param` with unit and description, `build()`
  with ready-made pieces, `current()`/`charge()` for custom nonlinear parts, `async` processes
  and `@Block.on(pin)` callbacks for digital, `Circuit` wired by constructor net names or
  `connect()`, `run()` returning `Waveform`s, eye diagrams and decoded data. SI floats only.
- **Why:** Matches the "IC as a Python block at its pins" idea, keeps parts short to write, and
  the constructor wiring style matches KiCad netlist import in phase 2.
- **Evidence:** [[Pin API sketch]]; `examples/sketch_rs422_channel.py`.
- **Who decided:** Sam, 2026-12-01: "Signed off". The six review questions got no separate
  answers, so the recommended defaults listed in the sketch's Resolution section were taken;
  those specific defaults are confirmed only by that sign-off.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
