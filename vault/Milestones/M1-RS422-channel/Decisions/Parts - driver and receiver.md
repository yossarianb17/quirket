# Decisions: parts / driver and receiver

## 2026-12-01: AM26C31 is a push-pull stage fitted to VOL and |VOD|, edge calibrated to 5 ns

- **What:** Each output pulls to VCC through 51.3 ohm (scaled by s(t)) and to GND through
  10 ohm (scaled by 1 - s(t)); s ramps linearly over `t_ramp` after tpd = 7 ns. `t_ramp` is set
  by `validation/benches/calibrate_am26c31.py` so differential 10-90 % into 100 ohm is 5 ns.
  Quiescent 25 uA per channel. Supply current flows through the VCC pin.
- **Why:** Fits the two numbers that set the line signal (|VOD| 3.1 V typ, VOL 0.2 V typ,
  SLLS103P 5.5). A linear resistor cannot also hit VOH 3.4 V at 20 mA; the model gives a
  higher VOH (see calibration output). Linear-in-control stage keeps the SPICE twin simple
  (two B sources and a PWL).
- **Evidence:** [[AM26C31]]; `validation/runs/M1-RS422-channel/calibration/am26c31.json`.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-01: AM26C32 is R/C inputs to a mid-supply bias plus a hysteresis comparator

- **What:** 17 kohm from each input to an internal bias (two 4 kohm), 5 pF per input
  (assumption, not in the datasheet), thresholds +/-30 mV (60 mV hysteresis), tpd 17 ns,
  starts high (fail-safe), 2.5 mA quiescent per channel.
- **Why:** SLLS104M 5.6/5.7 typical values; fail-safe text in section 3. The comparator is a
  `watch`, so the decision time is interpolated inside the step.
- **Evidence:** [[AM26C32]].
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
