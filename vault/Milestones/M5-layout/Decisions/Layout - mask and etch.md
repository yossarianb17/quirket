# Decisions: layout / solder mask that follows the traces, and etched tracks

## 2026-12-07: `mask_fill` and `etch` on the stackup; the 2D solver takes trapezoids and regions

- **What:** The cross-section solver (`layout/xsection.py`) takes dielectric regions
  (`Geometry.regions`, per-cell er) and trapezoid conductors (`Rect.inset_top`,
  `inset_bottom`). The stackup gains two options, in the stackup file or `[layout]`:
  `mask_fill` (0 or "conformal": the mask is a coat of its thickness over the tracks and the
  substrate between them; 1 or "fill": the earlier slab from the substrate to mask + t over
  the whole width; values between fill that share of the gap) and `etch` (etch factor: the
  side away from the foot is narrower by `etch * 2 t`; foot on the substrate for outer
  layers, on the thicker neighbouring dielectric for inner ones). Unset `mask_fill` keeps the
  earlier layered model, so existing runs do not change. Line caches key on the stackup.
- **Why:** Issue #64 from the PCB trial: LPI mask follows the copper, so the filled slab put
  too much mask in the field and read Zdiff low; real tracks are trapezoids.
- **Evidence:** `tests/test_mask_etch.py`: filled mask equals the earlier model (1e-3, grid
  lines differ), conformal > half > fill in Z, etch raises Z, trapezoid grid nodes, options
  parsed from file and `[layout]`; and the gate `test_against_openems` against openEMS (FDTD,
  built from source; `validation/benches/openems_mask_etch.py`, two meshes, run
  `validation/runs/M5-layout/20261207-m5-mask-checks/`), 3 % stated: all 7 within 0.71 % (single: conformal -0.31 %, filled -0.16 %, etch 0.5 -0.71 %;
  pair Zodd: conformal -0.18 %, filled -0.16 %, etch + conformal +0.02 %; Zeven conformal
  -0.53 %), mesh change up to 0.61 %.
- **Not yet:** the viewer's Layout tab does not read the project's stackup file or options;
  mask thickness on the track sidewalls is taken equal to that on top.
- **Who decided:** Sam asked for the issues fixed ("send it"); design Claude, confirmed: no.
- **Supersedes:** none (the layered mask stays the default)

## History
| date | decision | replaced because | who |
|---|---|---|---|
