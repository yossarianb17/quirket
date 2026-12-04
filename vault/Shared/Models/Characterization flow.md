# Characterization flow: choosing models, stating confidence, characterizing a board

How an agent answers "fully characterize this board and make sure it behaves as designed" for
any board Quirket imports. Proposed by Claude, 2026-12-04, confirmed: no.

## 1. Confidence of a model
Every block states `confidence` (`quirket.core.block.CONFIDENCE`), strongest first:

| Level | Meaning | Reported as |
|---|---|---|
| measured | fitted to a measurement of this part or design | a value |
| maker model | the maker's SPICE or S-parameter model | a value |
| datasheet typ | typical figures from the datasheet | a typical value |
| fitted | free parameters fitted to datasheet curves or tables | a value with the fit error |
| bounds | datasheet limits only | a range: run both ends |
| corners | one corner of a datasheet range, picked by the bench | one row per corner |
| physics | geometry and material data, no part datasheet | a value with the material spread |
| assumed | no source | "indicative" only, never a pass |

A result's confidence is the weakest on its signal path. The app lists it per block
(`confidence` in each part's blocks).

## 2. Choosing a model for a part
1. A library part for the MPN (`quirket import` maps it): use it.
2. Else the maker's SPICE card: wrap it on the matching element (diode, BJT, MOSFET, JFET).
3. Else the datasheet: a behavioural block from its typical figures; where only limits are
   given, a `corner` parameter, never a made-up typical.
4. Else physics (coils from winding, ferrite from the material curve): read the schematic
   notes (`quirket import` prints loose sheet text by part, e.g. "FT37-43: 10T").
5. Else an assumption, recorded in the board's `quirket.toml` with its reason, and the claim
   that depends on it is reported as indicative.
Any new part type goes into Quirket with a test against a reference (ngspice or a datasheet
figure at a stated tolerance) before it feeds a conclusion. No per-board scripts.

## 3. Characterizing a board
1. `quirket import <kicad dir>`: fix unmapped or flagged parts natively (steps above).
2. List the design's claims, each with its source (sheet notes, README, datasheet). Every
   number on the schematic is a claim: gains, bias, frequencies, levels.
3. Per signal block, a bench in the board's `tests/claims.py`: DC bias, then the small-signal
   response (`Board.sparams` / `.ac`), then large-signal (transient: compression, oscillation
   start, switching).
4. Run the parts with `bounds`/`corners` at each end; report the spread.
5. Report a table per claim: claim, source, simulated, pass/fail/indicative, confidence,
   what would raise it (usually one measurement).
6. Keep the board, its runs and results in private project files unless it is an allowed
   example board.

## Links
- [[README]] (part models), [[Crystals]], [[Ferrite cores]], [[ADE-1]], [[Audio and op-amps]],
  [[Discrete transistors]]
