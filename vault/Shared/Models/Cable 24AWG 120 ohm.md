# Cable: generic 24 AWG 120 ohm twisted pair

- **Source:** no cable datasheet yet (assumption, confirmed: no). Numbers are generic for a
  24 AWG solid-copper, PE-insulated 120 ohm pair (Belden 9841 class).
- **Block:** `quirket.bridges.TwistedPair` (`model="lossless"` or `"lossy"`).

| Item | Value | Basis |
|---|---|---|
| Z0 (differential) | 120 ohm | nominal for RS-422/485 pair |
| Velocity factor | 0.66 (5.05 ns/m) | solid PE |
| Loop DC resistance | 0.1684 ohm/m | 2 x 84.2 ohm/km, 24 AWG Cu at 20 C |
| Skin effect | R_dc sqrt(1 + (r / 2 delta)^2) | round wire, r = 0.2555 mm |
| Dielectric loss | off | under 0.05 dB/100 m at 10 MHz for tan d 2e-4 |

Proximity effect is not included, so loss is likely low against a real datasheet. Replace the
values with the actual cable's datasheet and rerun the M1 sweep.
