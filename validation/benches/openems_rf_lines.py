"""openEMS reference for M6 stage D: Z0 and eps_eff of board cross-sections over frequency.

The same straight-line FDTD setup as the M5 bench (`validation/benches/openems_lines.py`: the
2D solver's geometry, PEC planes, PMC side walls, own voltage and current probes three planes
apart), but swept from 0.5 to 10 GHz and kept per frequency, so the dispersion that
`quirket.rf.board.SolvedLine` adds to the field-solved quasi-static values can be checked.
Lossless (PEC, tan d = 0): loss is not gated here. Each case at two mesh densities; the fine
one is the reference, the change between them is reported.

Run with an openEMS whose Python bindings import (`from openEMS import openEMS`):

    python validation/benches/openems_rf_lines.py OUT.json [case-name filter ...]

`validation/m6d_checks.py` compares OUT.json with SolvedLine.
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
F_MAX = 12e9
FREQS = np.linspace(0.5e9, 10e9, 39)
LENGTH = 20.0  # mm
PROBE_D = 2.0  # mm between probe planes (beta d < 1.2 rad at 10 GHz)

CASES = {
    "F.Cu 0.20 mm microstrip over In1": CrossSection("F.Cu", 0.2, "microstrip", None, "In1.Cu",
                                                     None, None),
    "F.Cu 0.50 mm microstrip over In1": CrossSection("F.Cu", 0.5, "microstrip", None, "In1.Cu",
                                                     None, None),
    "F.Cu 0.20 mm, GND fill 0.20 mm each side": CrossSection("F.Cu", 0.2, "microstrip", None,
                                                             "In1.Cu", 0.2, 0.2),
    "In2 0.20 mm offset stripline, In1 and B.Cu": CrossSection("In2.Cu", 0.2, "stripline",
                                                               "In1.Cu", "B.Cu", None, None),
}


def run_case_f(st: Stackup, xs: CrossSection, hmin_um: float, dx_mm: float,
             ratio: float = 1.3, hmax_frac: float = 0.5) -> dict:
    geo = geometry(st, xs, air=12.0, side=8.0)
    mm = 1e3
    strip = geo.conductors[0]
    fills = geo.conductors[1:]
    # transverse mesh: the 2D solver's own grading, in mm
    xk = [geo.x0, geo.x1] + [c.x0 for c in geo.conductors] + [c.x1 for c in geo.conductors]
    yk = [geo.y0, geo.y1] + [c.y0 for c in geo.conductors] + [c.y1 for c in geo.conductors]
    yk += [s[0] for s in geo.slabs] + [s[1] for s in geo.slabs]
    xf = {strip.x0, strip.x1} | {c.x0 for c in fills} | {c.x1 for c in fills}
    yf = {strip.y0, strip.y1} | {s[0] for s in geo.slabs} | {s[1] for s in geo.slabs}
    h = hmin_um * 1e-6
    ys = _axis(xk, xf, h, xs.width * 1e-3 * hmax_frac, ratio) * mm  # openEMS y = solver x (across)
    zs = _axis(yk, yf, h, xs.width * 1e-3 * hmax_frac, ratio) * mm  # openEMS z = solver y (up)
    xs_line = np.arange(-LENGTH / 2, LENGTH / 2 + dx_mm / 2, dx_mm)

    fdtd = openEMS(EndCriteria=1e-4, NrTS=400000)
    fdtd.SetGaussExcite(F_MAX / 2, F_MAX / 2)
    top = "PEC" if geo.ground_top else "PMC"
    bot = "PEC" if geo.ground_bottom else "PMC"
    # two planes: PEC side walls tie them together (else the plates carry a second TEM mode);
    # one plane: PMC sides, as the 2D solver's magnetic walls
    sides = "PEC" if geo.ground_top and geo.ground_bottom else "PMC"
    fdtd.SetBoundaryCond(["MUR", "MUR", sides, sides, bot, top])
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    grid = csx.GetGrid()
    grid.SetDeltaUnit(1e-3)
    grid.SetLines("x", xs_line)
    grid.SetLines("y", ys)
    grid.SetLines("z", zs)
    x0, x1 = xs_line[0], xs_line[-1]
    margin = 1.0  # mm: the line and its port resistors stop short of the absorbing ends
    xa0, xa1 = x0 + margin, x1 - margin
    for i, (ya, yb, er) in enumerate(geo.slabs):
        if er != 1.0:
            mat = csx.AddMaterial(f"d{i}", epsilon=er)
            mat.AddBox([x0, ys[0], ya * mm], [x1, ys[-1], yb * mm], priority=1)
    pec = csx.AddMetal("pec")
    pec.AddBox([xa0, strip.x0 * mm, strip.y0 * mm], [xa1, strip.x1 * mm, strip.y1 * mm],
               priority=10)
    for c in fills:  # coplanar fill, tied to the bottom plane at the box edge
        pec.AddBox([x0, c.x0 * mm, c.y0 * mm], [x1, c.x1 * mm, c.y1 * mm], priority=10)
        # the tie sits one cell inside the box: a PEC sheet on the PMC wall itself is lost
        edge = ys[1] if c.x0 < 0 else ys[-2]
        pec.AddBox([x0, edge, 0.0], [x1, edge, c.y1 * mm], priority=10)
    ports = []
    zb = strip.y0 * mm
    for k, (xa, xb) in enumerate([(xa0, 0.0), (xa1, 0.0)]):
        ports.append(fdtd.AddMSLPort(k + 1, pec, [xa, strip.x0 * mm, zb], [xb, strip.x1 * mm, 0],
                                     "x", "z", excite=-1 if k == 0 else 0,
                                     FeedShift=1.0, MeasPlaneShift=(LENGTH / 2 - margin) / 2, Feed_R=50,
                                     priority=10))
    # Own probes: voltage lines (bottom plane to strip) at x = -D, 0, +D and current loops
    # enclosing the whole (thick) strip at the same places. openEMS's MSL port integrates
    # current along a line at one face, which suits a zero-thickness strip only, and its probes
    # sit one cell apart, where beta * d is about 0.01 and the result is noise sensitive.
    xl = grid.GetLines("x")
    ux = np.array([xl[int(np.argmin(np.abs(xl - v)))] for v in (-PROBE_D, 0.0, PROBE_D)])
    for n, xv in enumerate(ux):
        pu = csx.AddProbe(f"mu{n}", p_type=0)
        pu.AddBox([xv, 0.0, 0.0], [xv, 0.0, zb])
    pad = 2.5 * hmin_um * 1e-3  # mm around the strip, outside its copper
    for n, xv in enumerate(ux):
        pi = csx.AddProbe(f"mi{n}", p_type=1, weight=1, norm_dir=0)
        pi.AddBox([xv, strip.x0 * mm - pad, strip.y0 * mm - pad],
                  [xv, strip.x1 * mm + pad, strip.y1 * mm + pad])
    path = tempfile.mkdtemp(prefix="oems_line_")
    t = time.time()
    fdtd.Run(path, verbose=0, cleanup=True, numThreads=os.cpu_count() or 1)
    f = FREQS
    u = UI_data([f"mu{n}" for n in range(3)], path, f).ui_f_val
    i = UI_data([f"mi{n}" for n in range(3)], path, f).ui_f_val
    d = float(np.mean(np.diff(ux))) * 1e-3
    # V(x) = A e^-jbx + B e^jbx, Z I(x) = A e^-jbx - B e^jbx, three equally spaced points:
    #   cos(b d) = (V- + V+) / (2 V0),   V- - V+ = 2j sin(b d) Z I0
    bd = np.arccos((u[0] + u[2]) / (2 * u[1]))
    bd_i = np.arccos((i[0] + i[2]) / (2 * i[1]))
    z = np.abs(np.real((u[0] - u[2]) / (2j * np.sin(bd) * i[1])))  # probe sign convention
    beta = np.real(bd) / d
    delay = beta / (2 * np.pi * f)  # s/m
    delay_i = np.real(bd_i) / d / (2 * np.pi * f)
    shutil.rmtree(path, ignore_errors=True)
    return {"f_hz": f.tolist(), "z0": z.tolist(), "delay_s_per_m": delay.tolist(),
            "delay_from_current_s_per_m": delay_i.tolist(),
            "cells": int(len(xs_line) * len(ys) * len(zs)), "seconds": round(time.time() - t, 1),
            "hmin_um": hmin_um, "dx_mm": dx_mm}


def main(out: str) -> None:
    out = str(Path(out).resolve())  # openEMS changes the working folder while it runs
    st = Stackup.from_pcb(read_pcb(PCB))
    res = {"openems": "openEMS with Python bindings", "cases": {}}
    if Path(out).exists():  # resume: keep cases already done
        res["cases"] = json.loads(Path(out).read_text()).get("cases", {})
    only = sys.argv[2:]
    for name, xs in CASES.items():
        if (only and not any(o in name for o in only)) or name in res["cases"]:
            continue
        coarse = run_case_f(st, xs, 4.0, 0.1, ratio=1.15, hmax_frac=0.25)
        fine = run_case_f(st, xs, 3.0, 0.08, ratio=1.1, hmax_frac=0.2)
        res["cases"][name] = {"xs": xs.__dict__, "coarse": coarse, "fine": fine}
        print(name, "done in", fine["seconds"], "s", flush=True)
        Path(out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
