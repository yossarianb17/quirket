# Decisions: SI / IBIS buffers

## 2026-12-04: IBIS buffer import: I-V tables with ramp-calibrated switching coefficients

- **What:** `quirket.io.ibis` reads `.ibs` files ([Component], [Package], [Pin], each
  [Model]: Model_type, C_comp, Vinl/Vinh, [Voltage Range] and the reference keywords, the four
  I-V tables, [Ramp]; typ/min/max columns, NA falls back to typ). `IBISBuffer` (category ic,
  confidence "maker model") is any model of any file: pins PAD, VCC, GND, A (data), EN
  (enable), Y (receiver); params file, model, corner, pin, package, init, t_pd. The pad
  current is `ku Ipu + kd Ipd + clamps` (new element `TableStage`, a `SwitchedStage` whose legs
  are tables; `Builder.table_driver`), C_comp die to GND, package R-L series with C at the
  pad. `ku`, `kd` ramp linearly in opposition; each edge's ramp time is calibrated so the
  20-80 % edge into the [Ramp] fixture (R_load, C_comp, no package) takes the file's dt. The
  fixture load goes to the pull-down reference for rising and the pull-up reference for
  falling (open drain: pull-up both ways; open source: pull-down): the usual reading of
  [Ramp], not checked against the IBIS text, which this session could not fetch whole.
- **Why:** Gap 4 (SI for fast interfaces) needs maker buffer models: every FPGA, PHY and
  memory vendor ships IBIS, rarely SPICE. Alternatives: [Rising/Falling Waveform] V-t
  extraction of ku(t), kd(t) (better edges; next step, the reader lists them as ignored);
  translating IBIS to a SPICE subcircuit (no gain: the element already writes B sources with
  `pwl()`, so ngspice runs the same model).
- **Evidence:** `src/quirket/io/ibis.py`, `src/quirket/parts/io_buffer.py`,
  `tests/test_ibis.py` with a synthetic file `tests/fixtures/ibis/demo.ibs` (no vendor data):
  DC load line against a root solve of the tables, 10 uV (four corner/load cases); calibrated
  20-80 % edge against [Ramp] dt, 0.5 % stated, 0.07 % worst seen (typ and max, both edges);
  whole buffer with package and clamps against ngspice 42 running its B-source form, 5 mV
  stated, 0.93 mV seen; receiver thresholds within 0.1 ns; enable and open drain.
- **Not yet:** V-t waveform tables, [Model Selector], series models, separate clamp reference
  rails, temperature. Not checked against a real vendor file in this repo (none may be
  published); Sam's FPGA and PHY files can be read from his machine.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
