"""M7 stage D checks: a run started from the app is the same run as ``quirket run``.

Reference: ``quirket run boards/rs422_uart_revC`` in a separate process (the CLI), saved to a
.qres. Under test: the app's ``transient`` test on the same project (``quirket.app.runs``,
on a thread, as the app's Tests step starts it), saved in its run folder with a manifest.
Tolerances, stated before the run:

D1 time axis   the same number of points and identical times (max abs dt = 0).
D2 signals     every recorded column (node voltages and source currents) identical (0).
D3 manifest    the app run's manifest names the test, project, Quirket commit, status
               "done" and the result file, and the run is listed in the run library (exact).

Usage: python validation/m7d_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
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


def col(res, k):
    a = np.asarray(res._analog)
    return a[:, res._col[k]] if a.shape[0] == len(res.t) else a[res._col[k]]


def main(argv=None):
    from quirket.app.runs import Runs
    from quirket.results import load

    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m7d-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        cli_file = Path(tmp) / "cli.qres"
        subprocess.run([sys.executable, "-m", "quirket.cli", "run", str(REVC), "-o", str(cli_file)],
                       cwd=ROOT, check=True, capture_output=True, text=True)
        ref = load(cli_file)

        runs = Runs()
        man = runs.start(REVC / "quirket.toml", "transient", {"stop": "auto"})
        while runs.active[man["id"]]["status"] == "running":
            time.sleep(0.5)
        run_dir = REVC / "runs" / man["id"]
        man = json.loads((run_dir / "manifest.json").read_text())
        app = load(run_dir / "result.qres")
        listed = any(m["id"] == man["id"] for m in runs.library(REVC / "quirket.toml"))

        checks = []
        same_n = len(app.t) == len(ref.t)
        dt_ = float(np.max(np.abs(app.t - ref.t))) if same_n else float("inf")
        checks.append({"check": f"D1 time axis, {len(ref.t)} points, max abs dt (s)", "worst": dt_,
                       "tol": 0.0, "pass": same_n and dt_ == 0.0})
        cols = sorted(set(ref._col) & set(app._col))
        worst, wcol = 0.0, ""
        if same_n:
            for k in cols:
                d = float(np.max(np.abs(col(app, k) - col(ref, k))))
                if d > worst:
                    worst, wcol = d, k
        else:
            worst = float("inf")
        miss = sorted(set(ref._col) ^ set(app._col))
        checks.append({"check": f"D2 signals, {len(cols)} columns, max abs difference (worst: {wcol or '-'}); "
                                f"columns in one run only: {len(miss)}",
                       "worst": worst, "tol": 0.0, "pass": worst == 0.0 and not miss and len(cols) > 50})
        ok = (man.get("status") == "done" and man.get("test") == "transient"
              and Path(man.get("project", "")).resolve() == (REVC / "quirket.toml").resolve()
              and man.get("quirket") not in (None, "", "unknown") and man.get("files") == ["result.qres"]
              and listed)
        checks.append({"check": "D3 manifest complete and run listed in the library", "worst": 0.0 if ok else 1.0,
                       "tol": 0.0, "pass": ok})
        checks.append({"check": "app run time (s)", "worst": man.get("seconds", 0.0), "tol": None, "pass": True,
                       "note": f"{man.get('seconds')} s, run {man['id']}"})
        import shutil

        shutil.rmtree(run_dir, ignore_errors=True)  # the run folder sits in the board's runs/ (ignored)

    passed = all(c["pass"] for c in checks)
    resj = {"commit": commit(), "checks": checks, "pass": passed}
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
        f"# Run {run_id}: is a run started from the app the same as the CLI run?", "",
        "> Generated by `validation/m7d_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does the app's Tests step (transient test, run on a thread, saved with "
         "a manifest) give exactly the run `quirket run` gives?"),
        "- **Setup:** rev C (`boards/rs422_uart_revC`), stop from its `[run]` table.",
        "- **Reference:** `quirket run` in a separate process.",
        "- **Tolerance (stated before the run):** exact, per row below.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict and next step", "",
        ("All checks pass: the app's runs are the CLI's runs, with a manifest. Next: stage E "
         "(verification against reference files, compare runs)." if r["pass"]
         else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
