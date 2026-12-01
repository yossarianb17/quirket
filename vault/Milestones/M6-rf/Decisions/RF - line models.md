# Decisions: RF / line models

## 2026-12-01: ideal, RLGC and microstrip lines as (Zc, gamma); published microstrip formulas

- **What:** Every line is a characteristic impedance `zc(f)` and propagation constant
  `gamma(f)` turned into S by a closed form that does not overflow for long lossy lines.
  RLGC: per-metre R, L, G, C plus `r_skin sqrt(f)` and loss tangent. Microstrip:
  Hammerstad-Jensen 1980 static Z0 and ereff with thickness correction; Kirschning-Jansen
  dispersion of ereff and Z0 with the physical w/h (as Qucs; scikit-rf's default feeds the
  thickness-corrected width, 0.09 % apart at most on the four test substrates);
  Hammerstad-Jensen conductor loss with current-distribution and roughness factors, and the
  usual dielectric loss, both from the dispersed Z0 and ereff (as ADS and scikit-rf's
  default). The lossy line's Zc is complex, from equivalent R = 2 alpha_c Z0 and
  G = 2 alpha_d / Z0; scikit-rf keeps Zc real apart from tan d, so lossy S differs by about
  0.02 on 50 mm of FR-4 (reported, not gated). A zero-thickness strip still has conductor
  loss (scikit-rf drops it). At DC a frequency-domain line is its series resistance.
- **Why:** These are the formulas most RF tools use and they have independent
  implementations to check against. The complex Zc follows from the line's own R and G, so
  S stays consistent with a RLGC description at low frequency.
- **Evidence:** [[Run 20261201-m6a-checks]] A5, A6 (Z0, ereff to 6e-10 of scikit-rf in Qucs
  mode; loss within 1.3 %), A7 (Pozar Example 3.7 within 0.6 %); `src/quirket/rf/lines.py`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
