# Ferrite cores: frequency-dependent permeability

- **Code:** `quirket.parts.ferrite` (`material(name)`, `winding()`); used by `ToroidCoil` and
  `Transformer` when given `material = "fair-rite 43"` (or `"67"`).
- **Data:** Fair-Rite complex permeability tables, thinned and embedded with their source:
  43: `43-Material-publish.csv` (Feb-20), mu_i 800. 67: `67-Material_publish.csv` (Dec-15),
  mu_i 40. Confidence: maker's typical curve.
- **Model:** mu(f) is fitted as mu_inf plus a sum of first-order (relaxation) and damped
  second-order terms with positive weights (NNLS), on a dense grid between the table's points.
  Each term is one passive section of a series chain (parallel L-R, or L-R-C), so the same
  winding works in DC, transient and AC with no frequency-domain trick. Resonant terms are only
  offered where the table has data to pin them (up to 3x f_max). The fit is then pruned (the
  weakest term dropped while the worst error stays within 20 %), so the network has about 18
  sections and no extreme values: a transformer with leakage on the full fit (43 sections,
  farad-sized capacitors) failed to start in time.
- **Fit error (worst, relative):** 43 3.4 % from 10 kHz to 250 MHz; 67 5.7 % from 1 MHz to
  100 MHz. The circuit sees the fit, and `mu_fit()` returns exactly what it sees.
- **Transformer:** windings on an ideal multi-winding transformer (exact turns ratio), the
  magnetising winding on the primary, leakage (1 - k) as series L at |mu(f_leak)|.

**Limits (confirmed: no):** small-signal permeability only, no saturation or hysteresis;
the curve is at 25 C; part-to-part spread on mu_i is about +-20 % (Fair-Rite) and is not
in the curve. Winding capacitance is the user's `cp`.

**Validation:** `tests/test_part_types.py`: fit against the table (above), toroid impedance
against AL N^2 mu(f)/mu_i (3.5 %), transformer turns exact and equal to the earlier
one-frequency fit at 45 MHz (2 %).
