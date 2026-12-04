"""M8 stage A checks: digital lookahead (logic events that change nothing analog do not stop
the analog step) gives the same answers as landing on every event, at a fraction of the steps.

The benches are the ones in ``tests/test_digital_lookahead.py``. Each runs with the lookahead
and with ``digital_lookahead=False`` (every event time a breakpoint, the engine validated in M1
to M7). Tolerances, stated before the run:

A1 analog node     Divider bench (250 MHz clock, logic divider, CMOS driver into RC), 20 us:
                   max |dV| of the RC node on a 20001-point grid <= 0.01 x 3.3 V.
A2 driver edges    Same bench: 1.65 V crossings of the driver output, same count, |dt| <= 10 ps.
A3 sampled volts   Same bench with a block reading the RC node on every rising clock edge:
                   same sample times, max |dV| <= 0.01 x 3.3 V.
A4 watch chain     RC charged by a 1 ns ramp to 2 V, watch at 1.0 V, two 2 ns inverters, a driver;
                   busy 1 GHz clock beside it; reltol 1e-5. Logic edge times of the chain vs the
                   landing engine |dt| <= 30 ps, first edge vs scipy solve_ivp (rtol 1e-10)
                   reference 49.658 ns |dt| <= 30 ps.
A5 cost            Reported: analog steps and wall time of each bench both ways.

Usage: python validation/m8a_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import subprocess
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "validation" / "runs" / "M8-mixed-signal"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M8-mixed-signal" / "Runs"


def commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def benches():
    spec = importlib.util.spec_from_file_location(
        "lookahead_benches", ROOT / "tests" / "test_digital_lookahead.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def both(make, stop, **kw):
    out = {}
    for la in (True, False):
        t0 = time.perf_counter()
        c = make()
        r = c.run(stop, digital_lookahead=la, **kw)
        out[la] = (c, r, time.perf_counter() - t0)
    return out


def check(checks, name, worst, tol):
    checks.append({"check": name, "worst": float(worst), "tol": tol,
                   "pass": tol is None or worst <= tol})


def cost(checks, name, runs):
    (_, on, t_on), (_, off, t_off) = runs[True], runs[False]
    checks.append({"check": f"A5 {name}: steps / wall time (info)", "tol": None, "pass": True,
                   "worst": 0.0,
                   "note": (f"lookahead {on.engine.stats['steps']} steps {t_on:.2f} s; "
                            f"landing {off.engine.stats['steps']} steps {t_off:.2f} s; "
                            f"{on.engine.stats['digital_events']} digital events")})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m8a-checks")
    a = ap.parse_args(argv)
    m = benches()
    checks: list = []

    stop = 20e-6
    runs = both(m._divider_bench, stop)
    on, off = runs[True][1], runs[False][1]
    t = np.linspace(0, stop, 20001)
    dv = np.max(np.abs(np.interp(t, on.v("rc").t, on.v("rc").y)
                       - np.interp(t, off.v("rc").t, off.v("rc").y)))
    check(checks, "A1 RC node, divider bench 20 us, max |dV| (V)", dv, 0.033)
    x_on, x_off = on.v("drv").crossings(1.65), off.v("drv").crossings(1.65)
    same = len(x_on) == len(x_off)
    check(checks, f"A2 driver crossings ({len(x_on)} vs {len(x_off)}), max |dt| (s)",
          np.max(np.abs(np.asarray(x_on) - np.asarray(x_off))) if same else np.inf, 10e-12)
    cost(checks, "divider bench 20 us", runs)

    runs = both(lambda: m._divider_bench(sample=True), 5e-6)
    s_on = np.array(runs[True][0].blocks["S"].samples)
    s_off = np.array(runs[False][0].blocks["S"].samples)
    same = s_on.shape == s_off.shape and np.allclose(s_on[:, 0], s_off[:, 0])
    check(checks, f"A3 {len(s_on)} clocked reads of the RC node, max |dV| (V)",
          np.max(np.abs(s_on[:, 1] - s_off[:, 1])) if same else np.inf, 0.033)
    cost(checks, "sampling bench 5 us", runs)

    runs = both(m._watch_bench, 800e-9, reltol=1e-5)
    on, off = runs[True][1], runs[False][1]
    d_on, d_off = on.d("d3").events, off.d("d3").events
    same = [v for _, v in d_on] == [v for _, v in d_off]
    check(checks, f"A4 watch chain: {len(d_on)} logic edges vs landing engine, max |dt| (s)",
          np.max(np.abs(np.array([x for x, _ in d_on]) - np.array([x for x, _ in d_off])))
          if same else np.inf, 30e-12)
    check(checks, "A4 first edge vs scipy reference 49.658 ns, |dt| (s)",
          abs(d_on[1][0] - 49.658e-9), 30e-12)
    cost(checks, "watch bench 800 ns", runs)

    passed = all(c["pass"] for c in checks)
    res = {"commit": commit(), "checks": checks, "pass": passed}
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(res, indent=1, default=str))
    write_note(out, a.run_id, res)
    print((out / "run.md").read_text())
    return 0 if passed else 1


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:.0e}"
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        worst = c.get("note") or f"{c['worst']:.3g}"
        rows.append(f"| {c['check']} | {worst} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M8-mixed-signal", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: does the digital lookahead give the landing engine's answers?", "",
        "> Generated by `validation/m8a_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** With logic events that change nothing analog no longer stopping the "
         "analog step, are node voltages, driver edges, clocked voltage reads and watch "
         "crossings the same as with every event a breakpoint, and how many steps does it save?"),
        "- **Setup:** the benches of `tests/test_digital_lookahead.py`, both ways.",
        ("- **Reference:** the landing engine (`digital_lookahead=False`, validated M1 to M7); "
         "a scipy `solve_ivp` solution of the RC for A4."),
        "- **Tolerance (stated before the run):** per row, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict", "",
        ("All checks pass." if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)


if __name__ == "__main__":
    raise SystemExit(main())
