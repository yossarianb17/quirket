# LTST-C191KGKT green 0603 LED (Lite-On)

- **Datasheet:** Lite-On spec DS22-2000-228, revision L, effective 04/08/2026 (PDF at
  optoelectronics.liteon.com), read on 2026-12-01.
- **Block:** `quirket.blocks.Diode` through the part library entry `LTST-C191KGKT`
  (`quirket.library`), KiCad pin 1 = K, pin 2 = A (the rev C symbol's pin names).

| Item | Value | Section | Used as |
|---|---|---|---|
| VF at IF = 20 mA | 1.9 min, 2.4 max V (no typ given) | 3.3 | range check |
| VF bins | 4: 1.9-2.0 ... 8: 2.3-2.4 V (+/-0.1 V) | 4.1 | not modelled (one part) |
| Typical IF vs VF | about 2.0 V at 20 mA (read off the curve, +/-0.05 V) | fig. 2 | fit point, i_s = 3.2e-19 A with n = 2 |
| IR at VR = 5 V | 10 uA max | 3.3 | not modelled |

**Assumptions (confirmed: no):** emission coefficient n = 2 (the fig. 2 curve is too steep at
this scale to fit n); no series resistance.

**Validation status:** on rev C the LED sits behind R10 (1 k) at about 3 mA, where the model
gives about 1.9 V; the 3.1 mA LED branch in the rev C gate depends on VF only weakly.
