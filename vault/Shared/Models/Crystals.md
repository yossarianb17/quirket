# Crystals: Crystal, CoupledResonatorFilter

- **Blocks:** `quirket.parts.crystals.Crystal` (library `Crystal`), `CoupledResonatorFilter`
  (library `CoupledResonatorFilter`, alias `MCF2`). Both are `[blocks]` parts: the user gives
  the figures per part, because a crystal's part number does not fix them.
- **Model:** Butterworth-Van Dyke: series `lm`-`cm`-`rm` (one exact `series_rlc` element, no
  internal node, so the engine's node gmin cannot load its Q) in parallel with `c0`.

| Figure | Where it comes from | Confidence |
|---|---|---|
| f, CL | the order (datasheet) | datasheet |
| rm | ESR max (datasheet) | max bound |
| c0 | C0 max (datasheet) | max bound |
| cm | rarely published. No default: the block refuses without it. AT-cut fundamental range 5-30 fF, overtone n divided by n^2 (CTS "Crystal Basics"), `cm_corners(n)` | corners, or measured |

- `series_frequency(f, cm, c0, cl)` = f / sqrt(1 + cm / (c0 + cl)), exact for the lossless
  BVD (the usual 1 + cm/2(c0+cl) is its first-order form).
- **CoupledResonatorFilter:** a two-pole monolithic filter given by its datasheet figures
  (f0, 3 dB width, insertion loss, termination R // C). The arm and coupling values are solved
  numerically for a maximally flat pair meeting width, centre and loss on those terminations.
  Stopband follows from the two-pole shape, not from the datasheet's stopband figure, which the
  test checks as a bound. Spurious modes are not modelled.

**Validation:** `tests/test_part_types.py`: crystal impedance equals the BVD formula (1e-5) and
the lossless load resonance sits at the ordered f (0.05 Hz); the 45 MHz 15 kHz filter meets
its width (1 %), centre (50 Hz) and loss (0.02 dB) and agrees with ngspice .ac (0.01 dB), and
is 18.7 dB down at +25 kHz (datasheet 15 dB min). No measurement of a crystal yet: the way to
pin `cm` is a G3UUR or two-load-capacitor measurement of one crystal.
