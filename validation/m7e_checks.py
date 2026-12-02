"""M7 stage E checks: the app's Verify test reproduces the M1 ngspice comparison.

Reference: run 20261201-m1-gate (validation/runs/M1-RS422-channel/20261201-m1-gate/compare.json),
the lossless 10 m, 115.2 kbit/s case: Quirket vs ngspice-42 on the same netlist, tube error
per net (largest |dV| with a +/-50 ps slide) as a fraction of the ngspice peak-to-peak.
Under test: examples/m1_channel (the same channel as a one-board system) through the app's
Verify test (quirket.app.runs, its own process, reference "ngspice") and Compare test.
Tolerances, stated before this script's first run (a hand probe of the Verify test on
2026-12-02 had already given the M1 numbers):

E1 reproduces M1   per net, |tube error (% p-p) app - M1| <= 1e-4 percentage points and
                   |p-p app - M1| <= 1e-9 V, on TXA, TXB, RXA, RXB.
E2 verdict         the app's Verify passes at M1's tolerance (1 % of p-p, 50 ps).
E3 compare         Compare of the Verify run with a Transient run of the same project:
                   largest |dV| on the four nets = 0 (same circuit, same solver settings).

Needs ngspice (the shared library) and InSpice. Usage: python validation/m7e_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "validation" / "runs" / "M7-app"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M7-app" / "Runs"
PROJECT = ROOT / "examples" / "m1_channel" / "quirket.toml"
M1 = ROOT / "validation" / "runs" / "M1-RS422-channel" / "20261201-m1-gate" / "compare.json"
NETS = ["TXA", "TXB", "RXA", "RXB"]


def commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def wait(runs, man):
    while runs.active[man["id"]]["status"] == "running":
        time.sleep(0.5)
    return runs.get(PROJECT, man["id"])


def main(argv=None):
    from quirket.app.runs import Runs
    from quirket.io import ngspice

    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m7e-checks")
    a = ap.parse_args(argv)
    if not ngspice.available():
        raise SystemExit("ngspice is not installed; this check needs it")
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    m1 = next(r for r in json.loads(M1.read_text())
              if r["model"] == "lossless" and r["length_m"] == 10.0 and r["baud"] == 115200)

    runs = Runs()
    ver = wait(runs, runs.start(PROJECT, "verify", {"nets": ", ".join(f"ch/{n}" for n in NETS),
                                                    "reference": "ngspice", "tol_pct": "1",
                                                    "slide_ps": "50", "maxstep_ns": "1"}))
    if ver["status"] != "done":
        raise SystemExit(f"Verify failed: {ver.get('error')}")
    tr = wait(runs, runs.start(PROJECT, "transient", {"stop": "auto"}))
    cmp_ = wait(runs, runs.start(PROJECT, "compare", {"run_a": tr["id"], "run_b": ver["id"],
                                                      "nets": ", ".join(f"ch/{n}" for n in NETS)}))

    checks, worst_pct, worst_pp, wnet = [], 0.0, 0.0, ""
    rows = {x["net"].split("/")[-1]: x for x in ver["summary"]["nets"]}
    for n in NETS:
        d_pct = abs(rows[n]["tube_err_rel"] - m1["nets"][n]["tube_err_rel"]) * 100
        d_pp = abs(rows[n]["pp_V"] - m1["nets"][n]["pp_V"])
        if d_pct >= worst_pct:
            worst_pct, wnet = d_pct, n
        worst_pp = max(worst_pp, d_pp)
    checks.append({"check": f"E1 tube error vs M1, 4 nets, max abs difference (percentage points) (worst: {wnet})",
                   "worst": worst_pct, "tol": 1e-4, "pass": worst_pct <= 1e-4})
    checks.append({"check": "E1 reference p-p vs M1, 4 nets, max abs difference (V)",
                   "worst": worst_pp, "tol": 1e-9, "pass": worst_pp <= 1e-9})
    worst_app = max(x["tube_err_rel"] for x in rows.values()) * 100
    checks.append({"check": "E2 app Verify verdict at 1 % / 50 ps (worst net, % of p-p)",
                   "worst": worst_app, "tol": 1.0, "pass": bool(ver["summary"]["pass"]) and worst_app <= 1.0})
    if cmp_["status"] == "done":
        d = max(x["max_abs_V"] for x in cmp_["summary"]["nets"])
        checks.append({"check": "E3 Compare: Verify run vs Transient run, 4 nets, max abs dV (V)",
                       "worst": d, "tol": 0.0, "pass": d == 0.0})
    else:
        checks.append({"check": f"E3 Compare failed: {cmp_.get('error')}", "worst": float("inf"),
                       "tol": 0.0, "pass": False})
    checks.append({"check": "M1 / app tube error, % of p-p", "worst": 0.0, "tol": None, "pass": True,
                   "note": "; ".join(f"{n} {m1['nets'][n]['tube_err_rel'] * 100:.4f} / "
                                     f"{rows[n]['tube_err_rel'] * 100:.4f}" for n in NETS)})
    checks.append({"check": "reference", "worst": 0.0, "tol": None, "pass": True,
                   "note": ver["summary"]["reference"]})
    for m in (ver, tr, cmp_):  # the run folders sit in examples/m1_channel/runs/ (ignored)
        shutil.rmtree(m["dir"], ignore_errors=True)

    passed = all(c["pass"] for c in checks)
    resj = {"commit": commit(), "checks": checks, "pass": passed, "m1_run": "20261201-m1-gate"}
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
        f"# Run {run_id}: does the app's Verify test reproduce the M1 ngspice comparison?", "",
        "> Generated by `validation/m7e_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Run from the app (Verify, reference ngspice), does the M1 channel give "
         "the M1 gate's numbers, and does Compare see the same run twice as identical?"),
        "- **Setup:** `examples/m1_channel` (lossless 10 m, 115.2 kbit/s, 16 PRBS bytes, reltol 1e-5).",
        "- **Reference:** [[Run 20261201-m1-gate]] (Quirket vs ngspice-42, same netlist).",
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict and next step", "",
        ("All checks pass: verification from the app is the M1 comparison, and runs can be "
         "compared. Rev C itself has no ngspice reference (its MCU and UART blocks are digital "
         "and have no SPICE form), so rev C verification uses CSV or Touchstone references." if r["pass"]
         else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
