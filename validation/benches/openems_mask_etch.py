"""openEMS reference for issue #64: solder mask that follows the traces, and etched tracks.

F.Cu microstrips of the issue (0.10 mm FR-4 er 4.2, 35 um copper, 20 um LPI mask er 3.8): a
50 ohm single trace and a 100 ohm pair, with a conformal mask (``mask_fill`` 0), with the gap
filled (``mask_fill`` 1) and with trapezoid tracks (etch factor 0.5: top width w - t). Each
case is the same :class:`quirket.layout.xsection.Geometry` the 2D solver takes, built here in
openEMS (FDTD) as a 20 mm line: slabs and mask regions as dielectric boxes, tracks as PEC
(trapezoids as extruded polygons). A pair is cut along its middle: a PEC wall gives the odd
mode, a PMC wall the even mode; a single trace is cut through its centre by a PMC wall (half
the current: Z is halved back). Z0 and delay from three voltage and current probes, as in
`openems_lines.py`. Lossless.

Each case runs at two mesh densities; the fine result is the reference and the change between
them is the mesh uncertainty.

Run with openEMS's own Python (built from source into /opt/openEMS):

    /opt/openEMS/venv/bin/python validation/benches/openems_mask_etch.py OUT.json

`tests/test_mask_etch.py::test_against_openems` compares the recorded result
(validation/runs/M5-layout/20261207-m5-mask-checks/openems_mask_etch.json) with the 2D solver, 3 %.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from quirket.layout.xsection import Geometry, Rect, _axis, mask_regions

F_LO, F_HI, F_MAX = 0.5e9, 2e9, 4e9
LENGTH = 20.0  # mm
PROBE_D = 3.0  # mm between probe planes
MM = 1e-3
H, T, ER, MASK, ER_MASK = 0.10, 0.035, 4.2, 0.020, 3.8  # mm, the issue's stackup

# name: (trace width mm, gap mm or None for a single trace, mask_fill or None, etch, mode)
CASES = {
    "single, conformal mask": (0.1647, None, 0.0, 0.0, "single"),
    "single, filled mask": (0.1647, None, 1.0, 0.0, "single"),
    "single, etch 0.5, no mask": (0.1647, None, None, 0.5, "single"),
    "pair, conformal mask: odd": (0.1011, 0.10, 0.0, 0.0, "odd"),
    "pair, conformal mask: even": (0.1011, 0.10, 0.0, 0.0, "even"),
    "pair, filled mask: odd": (0.1011, 0.10, 1.0, 0.0, "odd"),
    "pair, etch 0.5 and conformal mask: odd": (0.1011, 0.10, 0.0, 0.5, "odd"),
}


def case_geometry(w, gap, mask_fill, etch, side=1.5, top=12.0) -> Geometry:
    """The case as the 2D solver's geometry, metres, centred on x = 0 (y up, ground at 0)."""
    h, t = H * MM, T * MM
    if gap is None:
        strips = [Rect(-w / 2 * MM, h, w / 2 * MM, h + t, 1.0, 0, inset_top=etch * t)]
    else:
        c = (gap + w) / 2
        strips = [Rect((s * c - w / 2) * MM, h, (s * c + w / 2) * MM, h + t, 1.0, k,
                       inset_top=etch * t) for k, s in enumerate((-1, 1))]
    half = side * MM
    regions = [] if mask_fill is None else mask_regions(strips, -half, half, h, True, t,
                                                        MASK * MM, ER_MASK, mask_fill)
    return Geometry(-half, half, 0.0, top * h, [(0.0, h, ER)], strips, ground_bottom=True,
                    regions=regions)


def run_case(geo: Geometry, mode: str, hmin_um: float, dx_mm: float, ratio: float,
             hmax_mm: float) -> dict:
    from CSXCAD import ContinuousStructure
    from openEMS import openEMS
    from openEMS.ports import UI_data

    mm = 1e3
    # the half with x >= 0 (solver x is openEMS y; solver y is openEMS z), the wall at 0
    strip = next(c for c in geo.conductors if c.x1 > 0)
    sx0, sx1 = max(strip.x0, 0.0), strip.x1
    yk = [0.0, geo.x1, sx0, sx1, strip.x0 + strip.inset_top, strip.x1 - strip.inset_top]
    regs = [r for r in geo.regions if r[2] > 0]
    yk += [max(r[0], 0.0) for r in regs] + [min(r[2], geo.x1) for r in regs]
    zk = [geo.y0, geo.y1, strip.y0, strip.y1] + [v for s in geo.slabs for v in s[:2]]
    zk += [v for r in regs for v in (r[1], r[3])]
    yk = [v for v in yk if 0.0 <= v <= geo.x1]
    h = hmin_um * 1e-6
    ys = _axis(yk, set(yk) - {geo.x1}, h, hmax_mm * 1e-3, ratio) * mm
    zs = _axis(zk, set(zk) - {geo.y1}, h, hmax_mm * 1e-3, ratio) * mm
    xs_line = np.arange(-LENGTH / 2, LENGTH / 2 + dx_mm / 2, dx_mm)

    fdtd = openEMS(EndCriteria=1e-4, NrTS=400000)
    fdtd.SetGaussExcite(F_MAX / 2, F_MAX / 2)
    wall = "PEC" if mode == "odd" else "PMC"
    fdtd.SetBoundaryCond(["MUR", "MUR", wall, "PMC", "PEC", "PMC"])
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    grid = csx.GetGrid()
    grid.SetDeltaUnit(1e-3)
    grid.SetLines("x", xs_line)
    grid.SetLines("y", ys)
    grid.SetLines("z", zs)
    x0, x1 = xs_line[0], xs_line[-1]
    for i, (za, zb, er) in enumerate(geo.slabs):
        if er != 1.0:
            csx.AddMaterial(f"d{i}", epsilon=er).AddBox([x0, ys[0], za * mm], [x1, ys[-1], zb * mm],
                                                        priority=1)
    for i, (ya, za, yb, zb, er) in enumerate(regs):  # later regions on top, as in the solver
        csx.AddMaterial(f"r{i}", epsilon=er).AddBox([x0, max(ya, 0.0) * mm, za * mm],
                                                    [x1, min(yb, geo.x1) * mm, zb * mm],
                                                    priority=2 + i)
    margin = 1.0
    xa0, xa1 = x0 + margin, x1 - margin
    pec = csx.AddMetal("pec")
    it = strip.inset_top
    poly = [[sx0 * mm, strip.y0 * mm], [sx1 * mm, strip.y0 * mm],
            [(sx1 - it) * mm, strip.y1 * mm],
            [(max(strip.x0 + it, 0.0) if strip.x0 < 0 else sx0 + it) * mm, strip.y1 * mm]]
    if strip.x0 < 0:  # a single trace cut through its centre: the half from the wall
        poly[3][0] = 0.0
        poly[0][0] = 0.0
    pec.AddLinPoly(points=np.array(poly).T, norm_dir="x", elevation=xa0, length=xa1 - xa0,
                   priority=100)
    zb = strip.y0 * mm
    for k, xa in enumerate((xa0, xa1)):
        fdtd.AddMSLPort(k + 1, pec, [xa, sx0 * mm, zb], [0.0, sx1 * mm, 0.0], "x", "z",
                        excite=-1 if k == 0 else 0, FeedShift=1.0,
                        MeasPlaneShift=(LENGTH / 2 - margin) / 2, Feed_R=50, priority=100)
    xl = grid.GetLines("x")
    ux = np.array([xl[int(np.argmin(np.abs(xl - v)))] for v in (-PROBE_D, 0.0, PROBE_D)])
    yc = (sx0 + sx1) / 2 * mm
    for n, xv in enumerate(ux):
        csx.AddProbe(f"mu{n}", p_type=0).AddBox([xv, yc, 0.0], [xv, yc, zb])
    pad = 2.5 * hmin_um * 1e-3
    for n, xv in enumerate(ux):
        csx.AddProbe(f"mi{n}", p_type=1, weight=1, norm_dir=0).AddBox(
            [xv, max(sx0 * mm - pad, 0.0), strip.y0 * mm - pad],
            [xv, sx1 * mm + pad, strip.y1 * mm + pad])
    path = tempfile.mkdtemp(prefix="oems_mask_")
    t0 = time.time()
    fdtd.Run(path, verbose=0, cleanup=True, numThreads=os.cpu_count() or 1)
    f = np.linspace(F_LO, F_HI, 31)
    u = UI_data([f"mu{n}" for n in range(3)], path, f).ui_f_val
    i = UI_data([f"mi{n}" for n in range(3)], path, f).ui_f_val
    d = float(np.mean(np.diff(ux))) * 1e-3
    bd = np.arccos((u[0] + u[2]) / (2 * u[1]))
    z = np.abs(np.real((u[0] - u[2]) / (2j * np.sin(bd) * i[1])))
    if mode == "single":
        z = z / 2  # half the strip carried half the current
    delay = np.real(bd) / d / (2 * np.pi * f)
    shutil.rmtree(path, ignore_errors=True)
    return {"z0": float(np.mean(z)), "z0_spread": float(np.ptp(z)),
            "delay_s_per_m": float(np.mean(delay)),
            "cells": int(len(xs_line) * len(ys) * len(zs)), "seconds": round(time.time() - t0, 1),
            "hmin_um": hmin_um}


def main(out: str, only: str | None = None) -> None:
    out = str(Path(out).resolve())  # openEMS runs in its own working folder
    res = {"openems": "from source, thliebig/openEMS-Project", "f_band_hz": [F_LO, F_HI],
           "stackup_mm": {"h": H, "t": T, "er": ER, "mask": MASK, "er_mask": ER_MASK},
           "cases": {}}
    if Path(out).exists():
        res["cases"] = json.loads(Path(out).read_text()).get("cases", {})
    for name, (w, gap, fill, etch, mode) in CASES.items():
        if name in res["cases"] or (only and only not in name):
            continue
        geo = case_geometry(w, gap, fill, etch)
        coarse = run_case(geo, mode, 4.0, 0.1, 1.25, 0.08)
        fine = run_case(geo, mode, 2.5, 0.1, 1.2, 0.05)
        res["cases"][name] = {"w_mm": w, "gap_mm": gap, "mask_fill": fill, "etch": etch,
                              "mode": mode, "coarse": coarse, "fine": fine,
                              "mesh_change_z0": abs(fine["z0"] / coarse["z0"] - 1)}
        print(name, json.dumps(fine), flush=True)
        Path(out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
