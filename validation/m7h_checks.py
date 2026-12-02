"""M7 stage H checks: the app's layout views show the M5 layout data and the run, unchanged.

The views draw numbers that other code computes (the M5 cross-section solver, the layout
step's sections, the plane solver, the run). Each check compares what the app serves with that
source at a tolerance stated here, before the run. All on rev C, in a temporary copy.

H1 trace map     For every track of rev C, the Z0, delay and DC resistance the board view serves
                 (`/api/tracemap`, ps/mm and mohm/mm) equal `quirket.layout.stackup.line_params`
                 on the same cross-section, to the page's rounding: |dZ0| <= 0.005 ohm,
                 |d delay| <= 5e-4 ps/mm, |dR| <= 5e-4 mohm/mm; tracks counted = tracks on the board.
H2 routes        For the app's board-copper run (Board copper effect, signal traces and power
                 planes): every circuit node the route view reads (each section's nodes, each pin
                 node) is a saved signal of the run (missing = 0); each section's segments join
                 end to end (gap <= 1e-3 mm) and add up to the section length (|d| <= 1e-6 mm);
                 the view's value at each node position equals the node's voltage (|dV| = 0).
H3 plane drop    At the middle of that run, the plane view's cell voltages lie between the
                 lowest and highest held pin voltages (overshoot <= 1e-9 V: a resistive sheet
                 has no interior extremes), and cells inside a held pin's pad sit at that pin's
                 voltage (|dV| <= 1e-6 V).
H2b, H3b         Added after the first run (20261202-m7h-checks) failed H2 and H3 as written; the
                 rows above are kept and still reported. H2b: a join between consecutive segments
                 that is not end to end lies inside one via or pad of the net (both ends within
                 its copper): such joins outside = 0 (the layout step treats overlapping copper as
                 one node, so a track may end anywhere on a via). H3b: as H3, but only cells whose
                 centre is inside the pad's copper (the plane solver's own `_in_pad` test) on a
                 layer the pad is on: |dV| <= 1e-6 V. H3's square around each pad also took cells
                 under SMD pads on the inner plane and cells past a round pad's edge.
H4 copper effect The app's per-pin differences (largest |dV| between ideal wires and board
                 copper) equal a direct recomputation from the two saved result files:
                 max |d| <= 1e-12 V, pins compared = pins in the summary.

Usage: python validation/m7h_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "validation" / "runs" / "M7-app"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M7-app" / "Runs"
REVC = ROOT / "boards" / "rs422_uart_revC"


def commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def wait(runs, project, man):
    while runs.active[man["id"]]["status"] == "running":
        time.sleep(1.0)
    return runs.get(project, man["id"])


def route_v(nodes, vals, f):
    """The page's routeV (app.js): linear between the cell nodes, equally spaced along the line."""
    n = len(nodes) - 1
    x = min(max(f, 0.0), 1.0) * n
    i = min(n - 1, math.floor(x))
    va, vb = vals[nodes[i]], vals[nodes[i + 1]]
    return va + (vb - va) * (x - i)


def h1(ws, checks):
    from quirket.io.kicad_pcb import read_pcb
    from quirket.layout.graph import Segment
    from quirket.layout.stackup import Stackup, cross_section, line_params
    from quirket.viewer.layoutview import TraceMap

    pcb = read_pcb(ws / "kicad" / "rs422_uart.kicad_pcb")
    t0 = time.time()
    rows = TraceMap(pcb, ws).compute()
    secs = time.time() - t0
    st = Stackup.from_pcb(pcb)
    cache: dict = {}
    dz = dtd = dr = 0.0
    n = with_z = 0
    for t, row in zip(pcb.tracks, rows, strict=True):
        if not t.net:
            continue
        n += 1
        lp = line_params(st, cross_section(pcb, st, Segment(t.net, t.layer, t.width, "", "", t.length,
                                                            t.x1, t.y1, t.x2, t.y2, t.mid)), cache)
        if lp is None:
            if row["z0"] is not None:
                dz = math.inf
            continue
        with_z += 1
        dz = max(dz, abs(row["z0"] - lp.z0))
        dtd = max(dtd, abs(row["td"] - lp.delay * 1e9))
        dr = max(dr, abs(row["r"] - lp.r_dc))
    total = sum(1 for t in pcb.tracks if t.net)
    checks.append({"check": f"H1 trace map vs line_params, {n} tracks ({with_z} over a plane), max |dZ0| ohm",
                   "worst": dz, "tol": 0.005, "pass": n == total and dz <= 0.005})
    checks.append({"check": "H1 max |d delay| ps/mm", "worst": dtd, "tol": 5e-4, "pass": dtd <= 5e-4})
    checks.append({"check": "H1 max |dR| mohm/mm", "worst": dr, "tol": 5e-4, "pass": dr <= 5e-4})
    z = [r["z0"] for r in rows if r and r["z0"] is not None]
    checks.append({"check": "H1 rev C tracks (info)", "worst": 0.0, "tol": None, "pass": True,
                   "note": f"Z0 {min(z):.1f} to {max(z):.1f} ohm (median {float(np.median(z)):.1f}); "
                           f"{len({r['kind'] for r in rows if r})} cross-section kinds; map solved in {secs:.0f} s"})


def h2_h3(run_dir, checks):
    from quirket.viewer.session import open_result

    data = open_result(run_dir / "result.qres")
    lay = data.routes()
    res = data.res
    cols = set(res._col)
    from quirket.layout.graph import _in_pad

    pads = {f"{p.ref}.{p.number}": p for f in data.pcb.footprints.values() for p in f.pads}

    def in_copper(x, y, net):  # one via or pad of the net holding the point, or None
        for v in data.pcb.vias:
            if v.net.lstrip("/") == net and math.hypot(x - v.x, y - v.y) <= v.size / 2 + 1e-6:
                return ("via", v.x, v.y)
        for k, p in pads.items():
            if p.net.lstrip("/") == net and _in_pad(p, x, y):
                return ("pad", k)
        return None

    missing, gap, dlen, dv, nsec, joins_out, joins = 0, 0.0, 0.0, 0.0, 0, 0, 0
    t_mid = 0.5 * (float(res.t[0]) + float(res.t[-1]))
    vals = data.values(t_mid)["v"]
    for q, m in lay["nets"].items():
        for node in m["pin_nodes"].values():
            missing += node not in cols
        for s in m["sections"]:
            nsec += 1
            missing += sum(x not in cols for x in s["nodes"])
            segs = s["segments"]
            for a, b in itertools.pairwise(segs):
                g = math.hypot(a["x2"] - b["x1"], a["y2"] - b["y1"])
                gap = max(gap, g)
                if g > 1e-3:
                    joins += 1
                    ca, cb = in_copper(a["x2"], a["y2"], q), in_copper(b["x1"], b["y1"], q)
                    joins_out += ca is None or ca != cb
            dlen = max(dlen, abs(sum(g["length_mm"] for g in segs) - s["length_mm"]))
            if all(x in vals for x in s["nodes"]):
                n = len(s["nodes"]) - 1
                for i, x in enumerate(s["nodes"]):
                    dv = max(dv, abs(route_v(s["nodes"], vals, i / n) - vals[x]))
    checks.append({"check": f"H2 routes: {len(lay['nets'])} nets, {nsec} sections; nodes not in the run",
                   "worst": float(missing), "tol": 0.0, "pass": missing == 0})
    checks.append({"check": "H2 largest gap between joined segments (mm)", "worst": gap, "tol": 1e-3,
                   "pass": gap <= 1e-3})
    checks.append({"check": f"H2b {joins} joins not end to end; those not inside one via or pad of the net",
                   "worst": float(joins_out), "tol": 0.0, "pass": joins_out == 0})
    checks.append({"check": "H2 max |sum of segment lengths - section length| (mm)", "worst": dlen, "tol": 1e-6,
                   "pass": dlen <= 1e-6})
    checks.append({"check": "H2 view's value at each node vs the node's voltage (V)", "worst": dv, "tol": 0.0,
                   "pass": dv == 0.0})

    pl = data.plane(t_mid)
    over, at_pin, checked, ncell = 0.0, 0.0, 0, 0
    at_pin_b, checked_b = 0.0, 0
    for q, n in pl.get("nets", {}).items():
        p = lay["power"][q]
        held = {x: vals[x] for x in set(p["pin_nodes"].values()) | {q} if isinstance(vals.get(x), float)}
        lo, hi = min(held.values()), max(held.values())
        cells = np.array([c[:5] for c in n["cells"]])
        ncell += len(cells)
        over = max(over, float(np.max(cells[:, 4] - hi)), float(np.max(lo - cells[:, 4])))
        for pin, node in p["pin_nodes"].items():
            pad = pads.get(pin)
            if pad is None or node not in held:
                continue
            r = min(pad.w, pad.h) / 2
            inside = (np.abs(cells[:, 0] - pad.cx) <= r) & (np.abs(cells[:, 1] - pad.cy) <= r)
            if inside.any():
                checked += 1
                at_pin = max(at_pin, float(np.max(np.abs(cells[inside, 4] - held[node]))))
            on = [i for i, ly in enumerate(n["layers"]) if ly in pad.layers or "*.Cu" in pad.layers]
            near = np.flatnonzero(np.isin(np.array([c[5] for c in n["cells"]]), on)
                                  & (np.abs(cells[:, 0] - pad.cx) < 10) & (np.abs(cells[:, 1] - pad.cy) < 10))
            idx = [i for i in near if _in_pad(pad, cells[i, 0], cells[i, 1])]
            if idx:
                checked_b += 1
                at_pin_b = max(at_pin_b, float(np.max(np.abs(cells[idx, 4] - held[node]))))
    checks.append({"check": f"H3 plane: {ncell} cells of {', '.join(pl.get('nets', {})) or 'no net'}; "
                            "overshoot past the held pin voltages (V)",
                   "worst": max(over, 0.0), "tol": 1e-9, "pass": ncell > 0 and over <= 1e-9})
    checks.append({"check": f"H3 cells inside {checked} held pins' pads vs the pin voltage (V)",
                   "worst": at_pin, "tol": 1e-6, "pass": checked > 0 and at_pin <= 1e-6})
    checks.append({"check": f"H3b cells inside the copper of {checked_b} held pins' pads, on the pad's layers (V)",
                   "worst": at_pin_b, "tol": 1e-6, "pass": checked_b > 0 and at_pin_b <= 1e-6})
    drops = {q: n["max_drop"] for q, n in pl.get("nets", {}).items()}
    checks.append({"check": "H3 largest drop at mid-run (info)", "worst": 0.0, "tol": None, "pass": True,
                   "note": ", ".join(f"{q} {d * 1e3:.3f} mV" for q, d in drops.items())})


def h4(man, checks):
    from quirket.results import load

    d = Path(man["dir"])
    on, off = load(d / "result.qres"), load(d / "layout_off.qres")
    worst = 0.0
    for p in man["summary"]["pins"]:
        a, b = on.v(p["node"]), off.v(p["net"])
        t = np.union1d(a.t, b.t)
        worst = max(worst, abs(float(np.max(np.abs(a.at(t) - b.at(t)))) - p["max_dV"]))
    s = man["summary"]
    checks.append({"check": f"H4 copper effect, {len(s['pins'])} pins: app vs recomputed from the files (V)",
                   "worst": worst, "tol": 1e-12, "pass": bool(s["pins"]) and worst <= 1e-12})
    top = s["pins"][0]
    pw = s["power"][0] if s["power"] else None
    checks.append({"check": "H4 rev C, what the copper changes (info)", "worst": 0.0, "tol": None, "pass": True,
                   "note": f"largest signal change {top['pin']} ({top['net']}) {top['max_dV'] * 1e3:.2f} mV, "
                           f"{top['tube_dV'] * 1e3:.3f} mV after the trace delay; "
                           + (f"largest supply drop {pw['pin']} {pw['drop_max_V'] * 1e3:.3f} mV "
                              f"({pw['R_ohm'] * 1e3:.2f} mohm); " if pw else "")
                           + f"run {s['seconds_off']:.0f} s ideal, {s['seconds_on']:.0f} s with copper"})


def main(argv=None):
    from quirket.app.runs import Runs

    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m7h-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    checks: list = []
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp) / "revc"
        shutil.copytree(REVC, ws, ignore=shutil.ignore_patterns("runs"))
        h1(ws, checks)
        runs = Runs()
        prj = ws / "quirket.toml"
        man = wait(runs, prj, runs.start(prj, "layout_effect", {"layout": "traces+power"}))
        if man["status"] != "done":
            raise SystemExit(f"board copper run failed: {man.get('error')}")
        h2_h3(Path(man["dir"]), checks)
        h4(man, checks)
    passed = all(c["pass"] for c in checks)
    as_b = all(c["pass"] for c in checks if not c["check"].startswith(("H2 largest gap", "H3 cells inside")))
    resj = {"commit": commit(), "checks": checks, "pass": passed, "b_pass": as_b}
    (out / "result.json").write_text(json.dumps(resj, indent=1, default=str))
    write_note(out, a.run_id, resj)
    return 0 if passed else 1


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:.0e}"
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        worst = c.get("note") or f"{c['worst']:.3g}"
        rows.append(f"| {c['check']} | {worst} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M7-app", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: do the app's layout views show the layout data and the run unchanged?", "",
        "> Generated by `validation/m7h_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does the board view's trace map give the M5 solver's numbers, do the "
         "route and plane views read the run's own nodes and copper, and does the Board copper "
         "effect test report what the two saved runs hold?"),
        ("- **Setup:** rev C (`boards/rs422_uart_revC`) in a temporary copy; Board copper effect "
         "with signal traces and power planes."),
        ("- **Reference:** `quirket.layout.stackup.line_params` (M5 stage B gate), the layout step's "
         "sections (M5 stage C gate), the saved results."),
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict and next step", "",
        ("All checks pass: the layout views draw the validated layout numbers and the run's "
         "own values." if r["pass"] else
         "H2 and H3 fail as written (stated too tightly: see H2b and H3b in the script); every other "
         "check passes. H2b and H3b replace them only if Sam accepts that." if r.get("b_pass")
         else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
