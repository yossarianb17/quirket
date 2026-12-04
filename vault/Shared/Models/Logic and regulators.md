# SN74LVC1G00 and the NCP1117, MC78M08, ME6211 regulators

| Part | Block | Datasheet | Model |
|---|---|---|---|
| SN74LVC1G00 | `ti.SN74LVC1G00` (general `_Logic` gates) | TI SCES212AC | NAND; tpd 2.3 ns (middle of 0.8-3.8 ns at 3.3 V); r_oh 37.5 / r_ol 25 ohm from VOH 2.4 V at -16 mA, VOL 0.4 V at 16 mA (VCC 3 V limits); VIH 2.0 / VIL 0.8 V. DBV pins 1 A, 2 B, 3 GND, 4 Y, 5 VCC. |
| NCP1117-5.0 | `onsemi.NCP1117` | onsemi NCP1117/D Rev. 30 (Feb 2021) | 5.0 V; dropout 0.95 V typ; 6.7 mV load regulation over 0-800 mA; 6 mA quiescent. SOT-223 1 GND, 2 OUT, 3 IN. |
| MC78M08C | `onsemi.MC78M00` | onsemi MC78M00/D Rev. 7 (Apr 2000) | 8.0 V; dropout 2.0 V; 25 mV over 5-500 mA; 3.2 mA bias. DPAK 1 IN, 2 GND, 3 OUT. |
| ME6211A33 | `microne.ME6211` | Microne ME6211 V20 | 3.3 V; dropout 120 mV at 100 mA; 9 mV over 1-100 mA; 30 uA. SOT23-3 (A) 1 VSS, 2 VOUT, 3 VIN. |

Only the voltage versions whose figures are cited are in the library. Regulators are the DC
`Regulator` element (see [[AP1117]]): no current limit, foldback or loop dynamics.

**Validation:** `tests/test_io_parts.py` (regulation and dropout; NAND driving an RF switch).
