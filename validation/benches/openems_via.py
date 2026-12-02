"""openEMS reference for M5 stage D (gate G4c): capacitance of a rev C signal via to its planes.

The via is the rev C default (0.3 mm drill, 0.6 mm pads on all four copper layers, KiCad's
default with unused pads kept), centred in a square PEC-walled cell of the rev C stackup. In1
and In2 are solid planes with a circular clearance hole whose diameter is the one
`quirket.layout.via.ViaModel` measures on the board (1.0 mm). The walls tie both planes and
two PEC lids (``LID`` mm above F.Cu and below B.Cu) to one ground. A lumped port from the top
lid down to the top pad drives the via; the bottom end is open, so at low frequency the port
sees Y = j w C (C via to ground, plus the small pad-to-lid capacitances). C comes from a fit of
Im(Y) / w = C (1 + w^2 L C) over 0.2 to 1.5 GHz (L: the port column and barrel in series).

The lids add a little pad-to-lid capacitance: the reference is the run with the lids 2 mm away,
and the change from 1 mm to 2 mm is reported with it, as is the change between two meshes.

Via inductance is not gated here: a via's loop inductance depends on where its return current
flows (stitching vias, plane edges), so a cell-size-dependent loop value is no reference for
the partial inductance of the closed form.

Run with openEMS's own Python:

    /opt/openEMS/venv/bin/python validation/benches/openems_via.py OUT.json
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

from quirket.io.kicad_pcb import read_pcb
from quirket.layout.stackup import Stackup
from quirket.layout.xsection import _axis

PCB = ROOT / "boards" / "rs422_uart_revC" / "kicad" / "rs422_uart.kicad_pcb"
DRILL, PAD, ANTIPAD = 0.3, 0.6, 1.0  # mm
CELL = 4.0  # mm, square cell
LID = 1.0  # mm air gap to the lids
F_FIT = (0.2e9, 1.5e9)
F_MAX = 6e9


def run(st: Stackup, planes: bool, h_um: float, lid: float = LID) -> dict:
    cu = {x.name: x for x in st.layers if x.kind == "copper"}
    top, bot = cu["F.Cu"], cu["B.Cu"]
    # openEMS z up: z = -(stackup z)
    z_top, z_bot = -top.z_top, -bot.z_bot
    z_lid_t, z_lid_b = z_top + lid, z_bot - lid
    h = h_um * 1e-3
    r = [DRILL / 2, PAD / 2, ANTIPAD / 2]
    xy_knots = [-CELL / 2, CELL / 2, 0.0] + [s * v for v in r for s in (-1, 1)]
    xy_fine = {s * v for v in r for s in (-1, 1)}
    xy = _axis(xy_knots, xy_fine, h, 0.15, 1.25)
    zk = [z_lid_t, z_lid_b] + [-x.z_top for x in st.layers if x.kind in ("copper", "dielectric")]
    zk += [-x.z_bot for x in st.layers if x.kind in ("copper", "dielectric")]
    zk = sorted({round(v, 6) for v in zk})
    zs = _axis(zk, set(zk), h * 2, 0.1, 1.25)

    fdtd = openEMS(EndCriteria=1e-5, NrTS=600000)
    fdtd.SetGaussExcite(F_MAX / 2, F_MAX / 2)
    fdtd.SetBoundaryCond(["PEC"] * 6)
    csx = ContinuousStructure()
    fdtd.SetCSX(csx)
    grid = csx.GetGrid()
    grid.SetDeltaUnit(1e-3)
    grid.SetLines("x", xy)
    grid.SetLines("y", xy)
    grid.SetLines("z", zs)
    lo, hi = -CELL / 2, CELL / 2
    for i, x in enumerate(st.layers):
        if x.kind == "dielectric":
            m = csx.AddMaterial(f"d{i}", epsilon=x.er)
            m.AddBox([lo, lo, -x.z_bot], [hi, hi, -x.z_top], priority=1)
    pec = csx.AddMetal("pec")
    for name in ("F.Cu", "In1.Cu", "In2.Cu", "B.Cu"):
        c = cu[name]
        za, zb = -c.z_bot, -c.z_top
        if name in ("In1.Cu", "In2.Cu") and planes:
            pec.AddBox([lo, lo, za], [hi, hi, zb], priority=5)
            # the clearance hole: dielectric of the neighbouring layer (er), above the plane
            er = next(x.er for x in st.layers if x.kind == "dielectric")
            hole = csx.AddMaterial(f"hole_{name}", epsilon=er)
            hole.AddCylinder([0, 0, za], [0, 0, zb], ANTIPAD / 2, priority=6)
        if name in ("F.Cu", "B.Cu") or planes:
            pec.AddCylinder([0, 0, za], [0, 0, zb], PAD / 2, priority=10)
    if planes:
        pec.AddCylinder([0, 0, z_bot], [0, 0, z_top], DRILL / 2, priority=10)
    w = 0.1
    port = fdtd.AddLumpedPort(1, 50, [-w / 2, -w / 2, z_top], [w / 2, w / 2, z_lid_t], "z",
                              excite=1.0, priority=12)
    path = tempfile.mkdtemp(prefix="oems_via_")
    t = time.time()
    fdtd.Run(path, verbose=0, cleanup=True, numThreads=os.cpu_count() or 1)
    f = np.linspace(*F_FIT, 27)
    port.CalcPort(path, f)
    y = port.if_tot / port.uf_tot
    wv = 2 * np.pi * f
    b = np.imag(y) / wv  # = C (1 + w^2 L C)
    k, c0 = np.polyfit(wv**2, b, 1)
    shutil.rmtree(path, ignore_errors=True)
    return {"c_f": float(c0), "fit_slope": float(k), "b_lo": float(b[0]), "b_hi": float(b[-1]),
            "g_max": float(np.max(np.abs(np.real(y)))), "cells": int(len(xy) ** 2 * len(zs)),
            "seconds": round(time.time() - t, 1), "h_um": h_um, "lid_mm": lid}


def main(out: str) -> None:
    out = str(Path(out).resolve())
    st = Stackup.from_pcb(read_pcb(PCB))
    res = {"openems": "from source, thliebig/openEMS-Project", "drill_mm": DRILL,
           "pad_mm": PAD, "antipad_mm": ANTIPAD, "cell_mm": CELL, "runs": {}}
    if Path(out).exists():  # resume
        res["runs"] = json.loads(Path(out).read_text()).get("runs", {})
    for key, h, lid in (("h20_lid1", 20.0, 1.0), ("h10_lid1", 10.0, 1.0),
                        ("h10_lid2", 10.0, 2.0)):
        if key in res["runs"]:
            continue
        res["runs"][key] = run(st, True, h, lid)
        print(key, json.dumps(res["runs"][key]), flush=True)
        Path(out).write_text(json.dumps(res, indent=1))
    runs = res["runs"]
    res["c_via_f"] = runs["h10_lid2"]["c_f"]
    res["mesh_change"] = abs(runs["h10_lid1"]["c_f"] / runs["h20_lid1"]["c_f"] - 1)
    res["lid_change"] = abs(runs["h10_lid2"]["c_f"] / runs["h10_lid1"]["c_f"] - 1)
    Path(out).write_text(json.dumps(res, indent=1))

if __name__ == "__main__":
    main(sys.argv[1])
