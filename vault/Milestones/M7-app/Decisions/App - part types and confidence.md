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

## History
| date | decision | replaced because | who |
|---|---|---|---|
