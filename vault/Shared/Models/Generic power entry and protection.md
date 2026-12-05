# Generic power entry and protection: LDO, TVS, ESD

Part types, not catalog parts: a project picks one per part in `[blocks]` and fills the figures
from that part's data sheet, citing its revision in the project
(`U3 = { part = "LDO", pins = { VIN = "1", GND = "2", EN = "3", VOUT = "5" }, params = {...} }`).
Code: `src/quirket/parts/generic.py`. Tests: `tests/test_generic_parts.py`.
Added 2026-12-05 for the PCB team trial's gap ("there are no models for the LDO, TVS or ESD
parts"). Proposed by Claude, confirmed: no.

## Spread (all three: `confidence = "corners"`, `corner` = typ / low / high)
| Type | typ | low | high |
|---|---|---|---|
| LDO | vout, v_drop, i_q | vout (1 - vout_tol), v_drop_max, i_q_max | vout (1 + vout_tol), v_drop, i_q_max |
| TVS | v_br (middle of min/max if none), c_j | v_br_min, leakage i_r at v_rwm, c_j | v_br_max, c_j_max |
| ESD | as TVS, c_io | as TVS, c_io | as TVS, c_io_max |
The sheet's maximum clamp v_c is met at `high`; other corners clamp at v_c x v_br / v_br_max
(assumption: sheets give the maximum only).

## Model
- LDO: the `Regulator` element (regulating, dropout, off) plus an EN input with hysteresis
  (state kept per accepted time step; off = high-impedance output, no ground current), an
  optional internal EN pull (up to VIN or down) and an optional current limit.
- TVS: SPICE junction diode; BV/IBV put v_br at i_t, RS puts v_c at i_pp, CJO = c_j
  (IS 1e-12 A, N 1, VJ 0.7 V, M 0.33). Bidirectional: two junctions in anti-series, each BV
  less the other's forward drop at i_t.
- ESD: IO to GND as the (bidirectional) clamp with c_io; with VCC connected, steering diodes
  to the rails (c_io / 2 each) and a one-way clamp VCC to GND.

## Validation (`tests/test_generic_parts.py`, against the defining figures)
- LDO: VOUT, dropout and ground current per corner, 1e-6 relative; EN on at v_en_on rising and
  off at v_en_off falling within 20 ns at 1 V/us; current limit 1e-6.
- TVS: v_br at i_t and v_c at i_pp within 0.5 % per corner, uni- and bidirectional; leakage at
  v_rwm within 5 % (low corner); capacitance at 0 V within 1 %. ESD: c_io within 1 %;
  steering into VCC and from GND a diode drop.
- Not validated against ngspice in this session (not installed); the junction is the same
  `JunctionDiode` validated against ngspice in `tests/test_part_types.py`.

## Not modelled
LDO loop dynamics, PSRR, ESR window, noise, thermal shutdown, soft start. TVS/ESD pulse heating
and the clamp's overshoot (package and copper inductance belong to the layout or a part).
