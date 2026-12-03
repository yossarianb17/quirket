# GALI-39

- **Datasheet:** Mini-Circuits GALI-39-D+ (die) REV. OR, M168961, 180731, read 2026-12-03. Its
  figures are measured on the die in an SOT-89 package on test board TB-313. The packaged
  GALI-39+ sheet (minicircuits.com) refused automated fetches.
- **Block:** `quirket.parts.minicircuits.GALI39` (SOT-89: 1 RF in, 3 RF out and DC, 2 and 4
  ground); library entry `GALI-39`.

| Item | Value | Source |
|---|---|---|
| Gain | 20.8 dB at 0.1 GHz (21.1 at 1 GHz) | p.3 |
| Return loss | in 12.5 dB, out 14 dB, DC-3 GHz (model: 50 ohm both) | p.3 |
| Vd | 3.1 / 3.5 / 3.9 V at 35 mA; +2.9 mV/mA | p.3 |
| Bias resistor | 249 ohm from 12 V (table, 1 % values) | p.4 |
| P1dB, OIP3, NF | 10.5 dBm at 7 GHz; 22.9 dBm, 2.4 dB at 2 GHz (not modelled) | p.3 |

**Model choices:** a linear inverting Thevenin output, S21 = 20.8 dB between 50 ohm ports. The
DC side holds the output at Vd(I) through an internal choke; the RF side is coupled through
an internal capacitor; they split at 100 kHz (not in the data sheet).

**Validation status:** S21 within 0.1 dB of 20.8 dB at 7-28 MHz with a choke-fed bias, return
loss below -26 dB, bias current within 3 % of 35 mA from 12 V through 249 ohm
(`tests/test_qsd_parts.py`). Against the data sheet only.
