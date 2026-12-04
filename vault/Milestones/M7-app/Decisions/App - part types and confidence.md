# App: part types and model confidence

Summary: [[M7-app]] "Design today". Detail notes: [[Characterization flow]], [[Crystals]],
[[Ferrite cores]], [[ADE-1]], [[Audio and op-amps]], [[Discrete transistors]].

## 2026-12-04: general part types for RF and audio boards, and a confidence on every model

- **What:** new elements `JFET`, `JunctionDiode` (ngspice level-1 / dioload equations),
  `SeriesRLC` (one exact high-Q arm), `IdealTransformer`; part types `Crystal`,
  `CoupledResonatorFilter`, ferrite permeability curves on `ToroidCoil` / `Transformer`
  (Fair-Rite 43, 67), `OpAmp` / `DualOpAmp`, and parts MMBFJ310 (corners), BAT54, ADE-1 (diode
  ring, fitted), LMC6482, LM380, DG449. `Block.confidence` / `trust()` with the levels in
  [[Characterization flow]]. `quirket import` lists loose schematic text by its nearest part.
- **Why:** an outside RF transceiver board needed them, and each is general. Crystals get no
  default motional capacitance because datasheets rarely give one: the bench runs the 5-30 fF
  AT-cut range. The J310 datasheet gives only limits, so the part takes a corner instead of a
  made-up typical. Confidence makes every result say how far it can be trusted.
- **Evidence:** `tests/test_part_types.py` (ngspice and datasheet comparisons, tolerances in
  each model note); `validation/benches/fit_ade1.py`.
- **Who decided:** Claude, from Sam's ask to "move towards simming as much as we can" and to
  "fully characterize this board"; the choices are confirmed: no.
- **Supersedes:** none

## 2026-12-04: potentiometers, per-bench solver settings, an op-amp below its swing

- **What:** a 3-pin resistor imports as a `Potentiometer` (wiper on pin 2, `position` 0-1);
  bench fixtures `potentiometer` and `resistor` (e.g. a volume control, an 8 ohm speaker);
  `[bench.X.run]` sets solver options (`method`, `max_step`, tolerances) for that bench only;
  an `Amplifier` whose supply falls below its output swings sits midway instead of failing Newton.
- **Why:** an oscillator at a few kHz never started at the default step, an audio bench needed a
  volume setting and a load, and an unpowered op-amp stopped the run. All are general.
- **Evidence:** `tests/test_part_types.py` (pot ratio to 1e-6, bench step, op-amp midway).
- **Who decided:** Claude, from Sam's "Let's get the remaining tests modeled"; confirmed: no.
- **Supersedes:** none

## 2026-12-04: weak pulls settle by their resistance

- **What:** a weak level ('H' / 'L') may carry its pull resistance (`pin.set(level, r=)`);
  disagreeing weak pulls settle as a divider (`resolve_weak`: 1 at 70 % of the rail or more, 0
  at 30 % or less, else 'X'). `Pull` and the PCA9554A input pull-up (100 k, SCPS127F) give
  theirs. A `LogicOutput` bridge drives its analog net only for a strong level: a part's weak
  internal pull is high impedance there and the board's resistors decide.
- **Why:** a 1 k pull-down against the expander's 100 k pull-up read 'X', so an analog switch
  stayed in its power-up state and the AGC detector never saw audio.
- **Evidence:** three tests in `tests/test_part_types.py` (one fails without the bridge change).
- **Who decided:** Claude; confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
