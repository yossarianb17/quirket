# Decisions: parts / supply behaviour

## 2026-12-05: Parts need their supply (Powered); RF switches go off below their VDD range

- **What:** `quirket.core.block.Powered`, a mixin any block can take (`class P(Powered, Block)`,
  `POWER = ("VCC", "GND")` naming the supply pin and its reference). With `vcc_min` set, the
  part watches the supply: below `vcc_min` its digital outputs show `unpowered` (X default, or
  0 / Z) and drives its logic makes are held back (gated when they land, in the kernel); above
  `vcc_min + vcc_hyst` each output takes the level its logic last asked for (X if none). A part
  whose state is lost overrides `on_power`. `vcc_min` None, an unconnected supply pin or a
  supply net no analog element touches: always powered, as before. TI SN74LVC1G14,
  SN74LVC2G17 and SN74LVC1G00 take 1.65 V (data sheets' recommended VCC). `SPnT` gains a `vdd`
  pin and `vdd_min`: all throws off below it, on the RF side's timeline; QPC6044 VDD on pin
  16 at 2.7 V (Rev. J p. 3).
- **Why:** Issue #58 from the PCB team's trial: logic and RF switch parts acted powered at
  0 V, so power sequencing and brown-out checks could not fail. A mixin rather than per-part
  code: any part, a user's own included, declares its supply. Replaying the last requested
  level suits combinational parts; sequential parts override `on_power`.
- **Evidence:** `tests/test_power.py`: crossing times against the ramps by hand (1 ps), a
  brown-out with the input changing in the dip, X / 0 / Z, hysteresis, a NAND, a user part
  whose state is lost, a generic SPnT and the issue's case (QPC6044 all off below 2.7 V).
- **Who decided:** Sam asked for the issues fixed ("yeah work on it"); design Claude,
  confirmed: no.
- **Supersedes:** none

## 2026-12-05: A bench, a test or the command line sets a supply's voltage

- **What:** `[bench.NAME.supply.SUPPLY]` (supply name or net) takes `volts` or a `pwl` ramp;
  `t.run(supply={...})` and `supply.NAME=V` from `--set` / `--sweep` override it for a run.
  The `[[supply]]` keeps its name, so its current is still reported. A bench drive on a net
  an ideal voltage source holds is an error naming the source and the setting to use. The
  app's bench editor writes the supply table back. A system bench refuses supply settings
  (they belong to a board's bench).
- **Why:** Issue #59: no way to corner or sweep a board's input range without removing the
  supply; a drive on the supply net failed with a singular matrix.
- **Evidence:** `tests/test_bench_supply.py`: corners and a ramp by name and by net, a run
  setting over the bench, a test cornering the supply, a `quirket test --sweep`, the errors.
- **Who decided:** Sam asked for the issues fixed; design Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-05: RFAmp supply draw given at its own voltage, with slope and temperature

- **What:** `RFAmp` (and `[blocks] ... bias = {...}`) takes `idd` at `v_idd` (the sheet's
  operating VDD; `v_on` when not given, the earlier behaviour), apart from the gain thresholds.
  `didd_dv` gives the slope: the draw is `idd + didd_dv (V - v_idd)` down to `v_off` (or where
  that line reaches 0 A, if higher), then linear to 0 A at 0 V, as a new tabulated load
  (`IVLoad`, a B source with `pwl()` in SPICE). `tc_idd` moves `idd` with `temp` from `t_ref`.
- **Why:** Issue #60: `idd` was the current at `v_on`, so a sheet's 60 mA at 5 V gave
  66.7 mA; setting `v_on` to fix it moved the gain threshold.
- **Evidence:** `tests/test_supply_draw.py`: the issue's case (60 mA at 5 V), slope, knee and
  temperature by hand (1e-6); `IVLoad` against ngspice's B source on a 0-7 V ramp (1 mV).
- **Who decided:** Sam asked for the issues fixed; design Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
