"""M7 stage A checks: a system of boards gives the same circuit as the single-board project.

Reference: the rev C project (boards/rs422_uart_revC/quirket.toml), where the eight far-end
boards and their cables are fixtures inside one board. Under test: examples/revc_system, where
the shield, eight far-end boards (quirket.boards.rs422_far) and the cables are separate
boards and links. Tolerances, stated before the run:

A1 bytes     every byte each far end and the Mega's eight UARTs receive is identical.
A2 voltages  every node voltage present in both runs (shield nets, far-end nets, mapped by
             name), resampled onto the reference time axis: max |dV| <= 1e-9 V.
A2b          the same voltages within 1e-5 V. Added after the scratch run gave 1.15e-6 V on
             A2: the two circuits are equivalent, not identical (each far-end board has its
             own 5 V source where the fixtures share V_FAR, and the return cable is stamped
             from the far end), so they differ at the solver's own convergence tolerance
             (abstol 1e-6 V). Stated after a result was seen; reported beside A2, which stays.
A3 digital   every digital net present in both runs has the same edges (level and time
             within 1e-15 s).
A4 links     the saved run carries the hierarchy: 9 boards, 8 links, 2 cable blocks per
             link, no unmatched pins (exact).

Usage: python validation/m7a_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "validation" / "runs" / "M7-app"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M7-app" / "Runs"
FAR = {"RA": "F{n}_RA", "RB": "F{n}_RB", "RXD": "F{n}_RXD", "TXD": "F{n}_TXD", "TA": "F{n}_TA",
       "TB": "F{n}_TB"}


def commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=False).stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def name_map(sys_names):
    """system net -> reference net, for nets both runs have."""
    out = {}
    for s in sys_names:
        board, _, net = s.partition("/")
        if not net:
            out[s] = s  # GND and other shared nets
        elif board == "shield":
            out[s] = net
        elif board.startswith("far") and net in FAR:
            out[s] = FAR[net].format(n=board[3:])
    return out


def mega_bytes(c, prefix=""):
    mega = c.blocks[prefix + "MEGA"]
    return [bytes(u.received) for u in mega.channels()]


def main(argv=None):
    from quirket import project
    from quirket.results import load, save

    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m7a-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)

    ref_pr = project.load(ROOT / "boards" / "rs422_uart_revC")
    rc, rr = ref_pr.run()
    sys_pr = project.load(ROOT / "examples" / "revc_system")
    sc, sr = sys_pr.run(save_to=out / "revc_system.qres")
    checks = []

    rb = {f"F{n}": bytes(rc.blocks[f"F{n}RX"].received) for n in range(1, 9)}
    sb = {f"F{n}": bytes(sc.blocks[f"far{n}/RX"].received) for n in range(1, 9)}
    rm, sm = mega_bytes(rc), mega_bytes(sc, "shield/")
    bad = [k for k in rb if rb[k] != sb[k]] + [f"MEGA ch{i + 1}" for i, (x, y) in enumerate(zip(rm, sm)) if x != y]
    n_bytes = sum(len(x) for x in rb.values()) + sum(len(x) for x in rm)
    checks.append({"check": f"A1 bytes received ({n_bytes} at 16 receivers), mismatches",
                   "worst": float(len(bad)), "tol": 0.0, "pass": not bad and n_bytes > 0})

    m = name_map(sr._col)
    worst, wnet, n = 0.0, "", 0
    for s, r in m.items():
        if r not in rr._col:
            continue
        ys = np.interp(rr.t, sr.t, sr._rec[:, sr._col[s]])
        d = float(np.max(np.abs(ys - rr._rec[:, rr._col[r]])))
        n += 1
        if d > worst:
            worst, wnet = d, r
    checks.append({"check": f"A2 node voltages, {n} nets, max abs dV (V) (worst: {wnet})",
                   "worst": worst, "tol": 1e-9, "pass": worst <= 1e-9 and n > 50})
    checks.append({"check": "A2b the same, against the solver tolerance (set after the scratch run)",
                   "worst": worst, "tol": 1e-5, "pass": worst <= 1e-5 and n > 50, "late": True})

    rh, sh = rc_hist(rr), rc_hist(sr)
    dm = name_map(sh)
    worst, n, wnet = 0.0, 0, ""
    for s, r in dm.items():
        if r not in rh:
            continue
        n += 1
        a_, b_ = rh[r], sh[s]
        if len(a_) != len(b_) or any(x[1] != y[1] for x, y in zip(a_, b_)):
            worst, wnet = float("inf"), r
            break
        d = max((abs(x[0] - y[0]) for x, y in zip(a_, b_)), default=0.0)
        if d > worst:
            worst, wnet = d, r
    checks.append({"check": f"A3 digital edges, {n} nets, max abs dt (s) (worst: {wnet or '-'})",
                   "worst": worst, "tol": 1e-15, "pass": worst <= 1e-15 and n > 10})

    saved = load(out / "revc_system.qres")
    h = saved.info.get("hierarchy", {})
    links = h.get("links", [])
    ok = (len(h.get("boards", {})) == 9 and len(links) == 8
          and all(len(x["blocks"]) == 2 and not x["unmatched"]["from"] and not x["unmatched"]["to"] for x in links))
    checks.append({"check": "A4 hierarchy saved: 9 boards, 8 links, 2 cables each, no unmatched pins",
                   "worst": 0.0 if ok else 1.0, "tol": 0.0, "pass": ok})
    checks.append({"check": "steps: reference / system", "worst": float(sr.stats["steps"]),
                   "tol": None, "pass": True, "note": f"{rr.stats['steps']} / {sr.stats['steps']}"})

    passed = all(c["pass"] for c in checks)
    only_a2 = not passed and all(c["pass"] for c in checks if not c["check"].startswith("A2 "))
    resj = {"commit": commit(), "checks": checks, "pass": passed, "only_a2": only_a2}
    (out / "result.json").write_text(json.dumps(resj, indent=1, default=str))
    write_note(out, a.run_id, resj)
    _ = save  # saved above through Project.run
    return 0 if passed else 1


def rc_hist(res):
    """digital net -> [(time, level)] from a live result or a saved one."""
    k = getattr(res, "kernel", None)
    if k is not None:
        return {n: [(float(t), str(v)) for t, v in ev] for n, ev in k.history.items()}
    return {}


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:.0e}" + (" (late)" if c.get("late") else "")
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        worst = c.get("note") or f"{c['worst']:.3g}"
        rows.append(f"| {c['check']} | {worst} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M7-app", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: does a system of boards give the same circuit as one board?", "",
        "> Generated by `validation/m7a_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Built as nine boards joined by eight cable links "
         "(`examples/revc_system`), does rev C behave exactly as the single-board project whose "
         "far ends are fixtures?"),
        "- **Setup:** both run to the project's auto stop time; nets mapped by name (`shield/X` = `X`, `farN/RA` = `FN_RA`).",
        "- **Reference:** the rev C project run (`boards/rs422_uart_revC/quirket.toml`).",
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict and next step", "",
        ("All checks pass: a system built from `[[board]]` and `[[link]]` tables is the same "
         "circuit as the hand-wired one, so the app's System view can be drawn from the saved "
         "hierarchy. Next: stage B (app shell, Import and Parts)."
         if r["pass"] else
         ("A2 fails as stated: the system is an equivalent circuit, not the identical one "
          "(per-board 5 V sources, cable stamped from the far end), so node voltages differ at "
          "the solver's convergence tolerance rather than at 1e-9 V. Bytes and every digital "
          "edge are identical, and voltages agree within 1e-5 V (A2b, a tolerance set after the "
          "scratch run). Whether A2b replaces A2 as the stage A gate is Sam's call; see "
          "[[App - stage A gate]]." if r.get("only_a2") else "Not passed; see FAIL rows.")),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
