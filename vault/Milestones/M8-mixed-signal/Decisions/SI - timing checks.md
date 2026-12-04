# Decisions: SI / timing checks

## 2026-12-04: Setup/hold and eye-mask checks on any run, analog or digital

- **What:** `quirket.si`: `setup_hold(clock, data, t_setup, t_hold, edge, vil, vih, window)`
  gives the setup and hold slack of one or many data nets at every clock edge (rise, fall,
  or both for DDR); on analog nets a level is valid only outside the vil..vih band, on
  digital traces from its change on, never while X or Z. `eye_mask(clock, data, mask)` folds
  data on the clock edges and lists every point inside a polygon mask (`rect_mask` for a
  keep-out box). Reports carry worst slack, violations and a summary.
- **Why:** Gap 4 of [[M8-mixed-signal]] (first part): source-synchronous interfaces (RGMII,
  QSPI, parallel ADC buses) fail on timing, which the existing UI-based `Eye` does not check.
  Reading waveforms after the run keeps one check for ideal logic and for board copper.
- **Evidence:** `tests/test_si.py`: exact slacks on digital traces; X never valid; band
  intervals on an analog ramp; an RGMII transmitter through driver stages into 5 pF loads:
  158 DDR edges, setup and hold slack 0.85 ns and 0.90 ns at 1 ns requirements (2 ns quarter
  period less the time in the band), violations at a 2 ns setup, mask pass and fail.
- **Not yet:** lossy lines in transient (lossy lines are AC-only today), IBIS import,
  jitter-aware (statistical) eyes.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
