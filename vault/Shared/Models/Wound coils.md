# Wound coils: AirCoil, ToroidCoil

- **Source:** physics and published formulas, no part datasheet. The core's AL comes from its
  maker's datasheet, given by the user per part.
- **Blocks:** `quirket.parts.coils.AirCoil`, `ToroidCoil` (library parts `AirCoil`,
  `ToroidCoil`, chosen with `[blocks] L1 = { part = "AirCoil", params = {...} }`).

| Item | Model | Basis |
|---|---|---|
| Air coil L | current sheet (Nagaoka, exact via elliptic integrals) minus Rosa's round-wire correction (G + H) | Nagaoka 1909; Rosa 1906; H series from Knight 2016 |
| Air coil Cp | Medhurst H x D | Medhurst 1947, Knight's fit |
| Toroid L | AL N^2 | core datasheet |
| Winding R | round-wire skin effect, exact (Bessel J0/J1), at `f_ac` | textbook |
| Core loss | `rp` given by the user | core Q data |

**Limits (confirmed: no):** one winding resistance at `f_ac`; no proximity effect (can double
R on close-wound coils), so Q is an upper bound; toroid self-capacitance is the user's `cp`.

**Validation:** `tests/test_open_board_gaps.py`: Quirket vs ngspice .ac on a ladder of these
parts (1e-6 relative); current sheet vs Wheeler (1 %); Nagaoka to the long-solenoid limit;
skin effect to its DC and thin-skin limits. No measurement of a wound coil yet.
