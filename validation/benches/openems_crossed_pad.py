"""openEMS reference for a track crossing a pad (M5 net graph: tracks join the pads they cross).

The geometry is the synthetic board of `validation/m6d_pad_checks.py`. It is a 0.36 mm
microstrip, 40 mm long, 35 um copper, on 0.2 mm of er 4.3 over a ground plane. The line is
lossless (PEC, tan d = 0). A 0.6 mm square pad is centred mid-line. There are three cases:

- ``line``: no pad.
- ``pad``: the bare pad.
- ``shunt``: the pad with a 100 ohm lumped resistor straight down to ground under the pad.

50 ohm lumped ports at the two line ends drive and load it. The shunt case runs at two mesh
densities, and the change between them is reported.

Run with an openEMS whose Python bindings import:

    python validation/benches/openems_crossed_pad.py OUT.json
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

from quirket.layout.xsection import _axis

W, H, T, ER = 0.36, 0.2, 0.035, 4.3  # mm, mm, mm, -
L = 40.0  # mm, port to port
PAD = 0.6  # mm, square, centred at x = 0
R_SHUNT = 100.0
F_MAX = 12e9
NRTS = 150000  # time-step cap, about 6 ns at the finest cell
FREQS = np.linspace(1e9, 10e9, 37)


def run(case: str, h_um: float) -> dict:
    h = h_um * 1e-3
    xe, ye, ztop = L / 2 + 4.0, 8.0, 8.0  # room for 8 PML cells
    xk = [-xe, xe, -L / 2, L / 2, 0.0, -PAD / 2, PAD / 2]
    xs = _axis([v * 1e-3 for v in xk], {v * 1e-3 for v in xk[2:]}, h * 1e-3 * 2, 0.25e-3,
               1.2) * 1e3
    yk = [-ye, ye, -W / 2, W / 2, -PAD / 2, PAD / 2, 0.0]
    ys = _axis([v * 1e-3 for v in yk], {v * 1e-3 for v in yk[2:]}, h * 1e-3, 0.5e-3, 1.2) * 1e3
    zk = [0.0, H, H + T, ztop]
    zs = _axis([v * 1e-3 for v in zk], {0.0, H * 1e-3, (H + T) * 1e-3}, h * 1e-3, 0.5e-3,
               1.2) * 1e3

    # 1 to 12 GHz, so next to no DC: a static charge left on the line does not decay through
    # absorbing walls and stalls the end criterion (a first run sat at -21 dB). 6 ns is many
    # transits of the 0.25 ns line.
    fdtd = openEMS(EndCriteria=1e-4, NrTS=NRTS)
    fdtd.SetGaussExcite((F_MAX + 1e9) / 2, (F_MAX - 1e9) / 2)
    fdtd.SetBoundaryCond(["PML_8", "PML_8", "PML_8", "PML_8", "PEC", "PML_8"])
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    grid = csx.GetGrid()
    grid.SetDeltaUnit(1e-3)
    grid.SetLines("x", xs)
    grid.SetLines("y", ys)
    grid.SetLines("z", zs)
    sub = csx.AddMaterial("sub", epsilon=ER)
    sub.AddBox([-xe, -ye, 0.0], [xe, ye, H], priority=1)
    pec = csx.AddMetal("pec")
    pec.AddBox([-L / 2, -W / 2, H], [L / 2, W / 2, H + T], priority=10)
    if case in ("pad", "shunt"):
        pec.AddBox([-PAD / 2, -PAD / 2, H], [PAD / 2, PAD / 2, H + T], priority=10)
    if case == "shunt":
        r = csx.AddLumpedElement("R1", ny="z", caps=True, R=R_SHUNT)
        r.AddBox([-0.1, -0.1, 0.0], [0.1, 0.1, H], priority=12)
    ports = [fdtd.AddLumpedPort(k + 1, 50, [x, -W / 2, 0.0], [x, W / 2, H], "z",
                                excite=1.0 if k == 0 else 0, priority=12)
             for k, x in enumerate((-L / 2, L / 2))]
    path = tempfile.mkdtemp(prefix="oems_pad_")
    t = time.time()
    fdtd.Run(path, verbose=0, cleanup=True, numThreads=os.cpu_count() or 1)
    f = FREQS
    for p in ports:
        p.CalcPort(path, f, ref_impedance=50)
    s11 = ports[0].uf_ref / ports[0].uf_inc
    s21 = ports[1].uf_ref / ports[0].uf_inc
    shutil.rmtree(path, ignore_errors=True)
    return {"f_hz": f.tolist(), "steps_cap": NRTS, "s11": [[float(v.real), float(v.imag)] for v in s11],
            "s21": [[float(v.real), float(v.imag)] for v in s21],
            "cells": int(len(xs) * len(ys) * len(zs)), "seconds": round(time.time() - t, 1),
            "h_um": h_um}


def main(out: str) -> None:
    out = str(Path(out).resolve())  # openEMS changes the working folder while it runs
    res = {"openems": "openEMS with Python bindings", "w_mm": W, "h_mm": H, "t_mm": T,
           "er": ER, "length_mm": L, "pad_mm": PAD, "r_shunt": R_SHUNT, "runs": {}}
    if Path(out).exists():  # resume
        res["runs"] = json.loads(Path(out).read_text()).get("runs", {})
    for key, case, h in (("line", "line", 30.0), ("pad", "pad", 30.0),
                         ("shunt", "shunt", 30.0), ("shunt_coarse", "shunt", 50.0)):
        if key in res["runs"]:
            continue
        res["runs"][key] = run(case, h)
        print(key, "done in", res["runs"][key]["seconds"], "s,", res["runs"][key]["cells"],
              "cells", flush=True)
        Path(out).write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
