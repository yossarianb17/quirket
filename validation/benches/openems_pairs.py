"""openEMS reference for M5 stage D (gate G4b): even and odd mode Z0 of rev C trace pairs.

A symmetric pair is cut along its middle: the half with a PEC wall on the cut is the odd mode,
the half with a PMC wall is the even mode. Each half is one straight 20 mm line of one rev C
cross-section, built in openEMS (FDTD) from the same `quirket.layout.stackup.geometry` the 2D
solver uses, with the strip moved off the wall by half the gap. Z0 and delay come from three
voltage and current probes, as in `openems_lines.py`. Lossless (PEC, tan d = 0).

Each case runs at two mesh densities; the fine result is the reference and the change between
them is reported as the mesh uncertainty.

Run with openEMS's own Python (built from source into /opt/openEMS):

    /opt/openEMS/venv/bin/python validation/benches/openems_pairs.py OUT.json

`validation/m5d_checks.py g4b` compares OUT.json with the 2D solver.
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

from CSXCAD import ContinuousStructure
from openEMS import openEMS
from openEMS.ports import UI_data

from quirket.io.kicad_pcb import read_pcb
from quirket.layout.stackup import CrossSection, Stackup, geometry
from quirket.layout.xsection import _axis

PCB = ROOT / "boards" / "rs422_uart_revC" / "kicad" / "rs422_uart.kicad_pcb"
F_LO, F_HI, F_MAX = 0.5e9, 2e9, 4e9
LENGTH = 20.0  # mm
PROBE_D = 3.0  # mm between probe planes

# (cross-section of one trace, edge gap in mm)
CASES = {
    "F.Cu 0.20 mm pair, 0.20 mm gap, over In1": (
        CrossSection("F.Cu", 0.2, "microstrip", None, "In1.Cu", None, None), 0.2),
    "In2 0.20 mm pair, 0.20 mm gap, In1 and B.Cu": (
        CrossSection("In2.Cu", 0.2, "stripline", "In1.Cu", "B.Cu", None, None), 0.2),
}


def run_case(st: Stackup, xs: CrossSection, gap: float, mode: str, hmin_um: float,
             dx_mm: float, ratio: float, hmax_frac: float) -> dict:
    geo = geometry(st, xs, air=12.0, side=8.0)
    mm = 1e3
    strip = geo.conductors[0]
    shift = (gap / 2 + xs.width / 2) * 1e-3  # strip centre from the wall, m
    sx0, sx1 = strip.x0 + shift, strip.x1 + shift
    side = geo.x1 + shift
    xk = [0.0, side, sx0, sx1]
    yk = [geo.y0, geo.y1, strip.y0, strip.y1]
    yk += [s[0] for s in geo.slabs] + [s[1] for s in geo.slabs]
    xf = {0.0, sx0, sx1}  # fine at the wall too: openEMS puts a PMC wall half a cell out
    yf = {strip.y0, strip.y1} | {s[0] for s in geo.slabs} | {s[1] for s in geo.slabs}
    h = hmin_um * 1e-6
    ys = _axis(xk, xf, h, xs.width * 1e-3 * hmax_frac, ratio) * mm  # across, wall at 0
    zs = _axis(yk, yf, h, xs.width * 1e-3 * hmax_frac, ratio) * mm  # up
    xs_line = np.arange(-LENGTH / 2, LENGTH / 2 + dx_mm / 2, dx_mm)

    fdtd = openEMS(EndCriteria=1e-4, NrTS=400000)
    fdtd.SetGaussExcite(F_MAX / 2, F_MAX / 2)
    top = "PEC" if geo.ground_top else "PMC"
    bot = "PEC" if geo.ground_bottom else "PMC"
    far = "PEC" if geo.ground_top and geo.ground_bottom else "PMC"
    wall = "PEC" if mode == "odd" else "PMC"
    fdtd.SetBoundaryCond(["MUR", "MUR", wall, far, bot, top])
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    grid = csx.GetGrid()
    grid.SetDeltaUnit(1e-3)
    grid.SetLines("x", xs_line)
    grid.SetLines("y", ys)
    grid.SetLines("z", zs)
    x0, x1 = xs_line[0], xs_line[-1]
    margin = 1.0
    xa0, xa1 = x0 + margin, x1 - margin
    for i, (ya, yb, er) in enumerate(geo.slabs):
        if er != 1.0:
            mat = csx.AddMaterial(f"d{i}", epsilon=er)
            mat.AddBox([x0, ys[0], ya * mm], [x1, ys[-1], yb * mm], priority=1)
    pec = csx.AddMetal("pec")
    pec.AddBox([xa0, sx0 * mm, strip.y0 * mm], [xa1, sx1 * mm, strip.y1 * mm], priority=10)
    zb = strip.y0 * mm
    for k, xa in enumerate((xa0, xa1)):
        fdtd.AddMSLPort(k + 1, pec, [xa, sx0 * mm, zb], [0.0, sx1 * mm, 0.0], "x", "z",
                        excite=-1 if k == 0 else 0, FeedShift=1.0,
                        MeasPlaneShift=(LENGTH / 2 - margin) / 2, Feed_R=50, priority=10)
    xl = grid.GetLines("x")
    ux = np.array([xl[int(np.argmin(np.abs(xl - v)))] for v in (-PROBE_D, 0.0, PROBE_D)])
    for n, xv in enumerate(ux):
        pu = csx.AddProbe(f"mu{n}", p_type=0)
        yc = (sx0 + sx1) / 2 * mm
        pu.AddBox([xv, yc, 0.0], [xv, yc, zb])
    pad = 2.5 * hmin_um * 1e-3
    for n, xv in enumerate(ux):
        pi = csx.AddProbe(f"mi{n}", p_type=1, weight=1, norm_dir=0)
        pi.AddBox([xv, sx0 * mm - pad, strip.y0 * mm - pad],
                  [xv, sx1 * mm + pad, strip.y1 * mm + pad])
    path = tempfile.mkdtemp(prefix="oems_pair_")
    t = time.time()
    fdtd.Run(path, verbose=0, cleanup=True, numThreads=os.cpu_count() or 1)
    f = np.linspace(F_LO, F_HI, 31)
    u = UI_data([f"mu{n}" for n in range(3)], path, f).ui_f_val
    i = UI_data([f"mi{n}" for n in range(3)], path, f).ui_f_val
    d = float(np.mean(np.diff(ux))) * 1e-3
    bd = np.arccos((u[0] + u[2]) / (2 * u[1]))
    z = np.abs(np.real((u[0] - u[2]) / (2j * np.sin(bd) * i[1])))
    delay = np.real(bd) / d / (2 * np.pi * f)
    shutil.rmtree(path, ignore_errors=True)
    return {"z0": float(np.mean(z)), "z0_spread": float(np.ptp(z)),
            "delay_s_per_m": float(np.mean(delay)),
            "cells": int(len(xs_line) * len(ys) * len(zs)), "seconds": round(time.time() - t, 1),
            "hmin_um": hmin_um}


def main(out: str) -> None:
    out = str(Path(out).resolve())  # openEMS runs in its own working folder
    st = Stackup.from_pcb(read_pcb(PCB))
    res = {"openems": "from source, thliebig/openEMS-Project", "f_band_hz": [F_LO, F_HI],
           "cases": {}}
    if Path(out).exists():
        res["cases"] = json.loads(Path(out).read_text()).get("cases", {})
    for name, (xs, gap) in CASES.items():
        for mode in ("even", "odd"):
            key = f"{name}: {mode}"
            if key in res["cases"]:
                continue
            coarse = run_case(st, xs, gap, mode, 6.0, 0.1, 1.2, 0.3)
            fine = run_case(st, xs, gap, mode, 4.0, 0.1, 1.15, 0.25)
            res["cases"][key] = {"xs": xs.__dict__, "gap_mm": gap, "mode": mode,
                                 "coarse": coarse, "fine": fine,
                                 "mesh_change_z0": abs(fine["z0"] / coarse["z0"] - 1)}
            print(key, json.dumps(fine), flush=True)
            Path(out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
