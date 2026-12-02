"""M7 stage G checks: the app's new part models and its comms (BER) test and report.

Each check compares the app with a reference at a tolerance stated here, before the run:

G1 BER = comms   The app's BER test (its own process) on a two-board chain (a band-pass two-port
   library     written as Touchstone, 2.0 to 2.2 GHz, then a matched thru), 4 and 20 Msym/s,
                 NF 2 dB: every row's Eb/N0 equals ``quirket.comms.ber_table`` called directly
                 on the same circuit's S-parameters: max |dEb/N0| <= 1e-12 dB.
G2 ideal path    The app's BER test through two matched thrus, 1 and 10 Msym/s, centre rows
                 (inside the data): |filtering (ISI) loss| <= 0.01 dB against the ideal QPSK
                 curve (M6 E2/E6 give |BER / theory - 1| <= 3e-3, a few thousandths of a dB).
G3 library part  Rev C with U1..U4 given explicitly as library parts in [blocks]
   by hand       ({ part = "AM26C31" } / "AM26C32") runs, from the app, exactly as rev C mapped
                 automatically: the same number of points, max |dV| and |dt| = 0.
G4 report        The report page's BER table shows each row's Eb/N0 and losses as the manifest
                 has them (to the 0.01 dB the page prints): mismatches = 0.

Usage: python validation/m7g_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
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
        time.sleep(0.3)
    return runs.get(project, man["id"])


def bandpass_s2p(path: Path):
    """A matched-ish one-pole band-pass (series RLC between 50 ohm ports), 2.0 to 2.2 GHz."""
    from quirket.rf import Network, touchstone

    f = np.linspace(1.6e9, 2.6e9, 401)
    w, w0, bw = 2 * np.pi * f, 2 * np.pi * 2.1e9, 2 * np.pi * 0.2e9
    L = 100.0 / bw  # series R-L-C with 2 x 50 ohm load: Q = w0 L / 100
    C = 1 / (w0 ** 2 * L)
    z = 1j * w * L + 1 / (1j * w * C)
    s21 = 100 / (100 + z)
    s11 = z / (100 + z)
    s = np.stack([np.stack([s11, s21], -1), np.stack([s21, s11], -1)], -2)
    touchstone.write(Network(f, s, 50.0, "bandpass"), path, comments="one-pole band-pass, M7 G1")


def main(argv=None):
    from quirket import project as qp
    from quirket.app.report import write_report
    from quirket.app.runs import Runs
    from quirket.comms import Band, ber_table
    from quirket.results import load

    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m7g-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    runs, checks = Runs(), []

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # G1 --------------------------------------------------------------------------------
        ws = tmp / "chain"
        ws.mkdir()
        bandpass_s2p(ws / "bp.s2p")
        (ws / "thru.s2p").write_text("# GHz S RI R 50\n1.6 0 0 1 0 1 0 0 0\n2.6 0 0 1 0 1 0 0 0\n")
        (ws / "quirket.toml").write_text(
            '[[board]]\nname = "filt"\ntouchstone = "bp.s2p"\n\n[[board]]\nname = "out"\ntouchstone = "thru.s2p"\n\n'
            '[[link]]\nfrom = "filt.P2"\nto = "out.P1"\n')
        prj = ws / "quirket.toml"
        params = {"ports": "filt/P1, out/P2", "band": "2.0e9, 2.2e9", "rates": "4e6, 20e6", "nf_db": "2"}
        m = wait(runs, prj, runs.start(prj, "ber", params))
        if m["status"] != "done":
            raise SystemExit(f"G1 run failed: {m.get('error')}")
        c = qp.load(prj).build()
        rates = [4e6, 20e6]
        margin = max(1.5 * 1.35 * max(rates), 20e6) * 1.01
        for b in c.blocks.values():
            if getattr(b, "network", None) is not None:
                b.network = b.network.extended(max(b.network.f[0] - margin - 0.2e9, 1.0),
                                               b.network.f[-1] + margin + 0.2e9)
        ref = ber_table({"path": Band(2.0e9, 2.2e9, lambda f: c.sparams(f, ["filt/P1", "out/P2"],
                                                                         unknown_tol_db=0.5), 2.0)}, rates)
        app = m["summary"]["rows"]
        same = len(ref) == len(app) and all(r["position"] == x["position"] for r, x in zip(ref, app))
        d = max(abs(r["ebn0_db"] - x["ebn0_db"]) for r, x in zip(ref, app)) if same else float("inf")
        checks.append({"check": f"G1 BER app vs comms library, {len(app)} rows, max abs dEb/N0 (dB)",
                       "worst": d, "tol": 1e-12, "pass": same and d <= 1e-12})
        checks.append({"check": "G1 rows (rate, carrier: Eb/N0, ISI loss dB)", "worst": 0.0, "tol": None,
                       "pass": True, "note": "; ".join(
                           f"{x['rate'] / 1e6:g} M {x['position']}: {x['ebn0_db']:.2f}, {x['isi_loss_db']:.2f}"
                           for x in app)})
        # G4 (on the G1 run) ----------------------------------------------------------------
        page = write_report(Path(m["dir"])).read_text()
        miss = 0
        for x in app:
            for k in ("ebn0_db", "isi_loss_db", "nf_loss_db", "total_loss_db"):
                if f"{x[k] + 0:.2f} dB" not in page:
                    miss += 1
        rows_on_page = len(re.findall(r"<tr><td>[^<]*sym/s</td>", page))
        checks.append({"check": f"G4 report: BER numbers missing from the page ({rows_on_page} rows shown)",
                       "worst": float(miss), "tol": 0.0, "pass": miss == 0 and rows_on_page == len(app)})

        # G2 --------------------------------------------------------------------------------
        ws2 = tmp / "thrus"
        ws2.mkdir()
        (ws2 / "t.s2p").write_text("# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n3 0 0 1 0 1 0 0 0\n")
        (ws2 / "quirket.toml").write_text(
            '[[board]]\nname = "a"\ntouchstone = "t.s2p"\n\n[[board]]\nname = "b"\ntouchstone = "t.s2p"\n\n'
            '[[link]]\nfrom = "a.P2"\nto = "b.P1"\n')
        prj2 = ws2 / "quirket.toml"
        m2 = wait(runs, prj2, runs.start(prj2, "ber", {"ports": "a/P1, b/P2", "rates": "1e6, 10e6"}))
        if m2["status"] != "done":
            raise SystemExit(f"G2 run failed: {m2.get('error')}")
        cen = [x for x in m2["summary"]["rows"] if x["position"] == "centre"]
        w2 = max(abs(x["isi_loss_db"]) for x in cen)
        checks.append({"check": f"G2 ideal path, {len(cen)} centre rows, max abs ISI loss (dB)", "worst": w2,
                       "tol": 0.01, "pass": len(cen) == 2 and w2 <= 0.01 and not any(x["unknown_data"] for x in cen)})

        # G3 --------------------------------------------------------------------------------
        r1 = tmp / "auto"
        r2 = tmp / "byhand"
        for d_ in (r1, r2):
            shutil.copytree(REVC, d_, ignore=shutil.ignore_patterns("runs"))
        # the kicad paths in quirket.toml are relative, so the copies read the same files
        txt = (r2 / "quirket.toml").read_text()
        (r2 / "quirket.toml").write_text(
            txt.rstrip("\n") + '\n\n[blocks]\nU1 = { part = "AM26C31" }\nU2 = { part = "AM26C31" }\n'
            'U3 = { part = "AM26C32" }\nU4 = { part = "AM26C32" }\n')
        pr2 = qp.load(r2 / "quirket.toml")
        pr2.build()
        rows = {r.ref: r.rule for r in pr2.rows}
        res = []
        for d_ in (r1, r2):
            mm = wait(runs, d_ / "quirket.toml", runs.start(d_ / "quirket.toml", "transient", {"stop": "auto"}))
            if mm["status"] != "done":
                raise SystemExit(f"G3 run failed: {mm.get('error')}")
            res.append(load(Path(mm["dir"]) / "result.qres"))
        A, B = res
        n_ok = len(A.t) == len(B.t)
        dt_ = float(np.max(np.abs(A.t - B.t))) if n_ok else float("inf")
        dv = 0.0
        if n_ok:
            for k in sorted(set(A._col) & set(B._col)):
                aa, bb = np.asarray(A._analog), np.asarray(B._analog)
                ca = aa[:, A._col[k]] if aa.shape[0] == len(A.t) else aa[A._col[k]]
                cb = bb[:, B._col[k]] if bb.shape[0] == len(B.t) else bb[B._col[k]]
                dv = max(dv, float(np.max(np.abs(ca - cb))))
        by_hand = all(rows.get(u) == "part library" for u in ("U1", "U2", "U3", "U4"))
        checks.append({"check": f"G3 rev C, U1..U4 by hand vs automatic, {len(A.t)} points, max abs dV and dt",
                       "worst": max(dv, dt_), "tol": 0.0,
                       "pass": n_ok and dv == 0.0 and dt_ == 0.0 and by_hand and set(A._col) == set(B._col)})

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
        f"# Run {run_id}: do the app's part models, BER test and report agree with their references?", "",
        "> Generated by `validation/m7g_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does the app's BER test give what `quirket.comms` gives, the ideal curve "
         "on an ideal path, and does a part given a library model by hand run exactly as the "
         "automatic match; does the report show the run's numbers?"),
        "- **Setup:** synthetic two-board chains written by the script; rev C (`boards/rs422_uart_revC`).",
        "- **Reference:** `quirket.comms.ber_table` (validated in M6 E1), the ideal QPSK curve, the automatic rev C run, the manifest.",
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "## Verdict and next step", "",
        ("All checks pass: the app's comms test is the comms library's, parts given models by "
         "hand behave as the automatic match, and reports carry the run's numbers." if r["pass"]
         else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
