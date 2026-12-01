"""M1 gate: one RS422 channel against ngspice, plus the three behavior checks.

Tolerances (stated before running, from the M1 milestone note):
* Voltage: on TXA, TXB, RXA, RXB, the largest |Quirket - ngspice| after allowing a +/-50 ps time
  slide ("tube" error) is at most 1 % of the ngspice peak-to-peak of that net.
* Edge time: every 0 V crossing of the differential TX and RX voltages, and every receiver
  threshold crossing (+/-30 mV, the AM26C32 hysteresis band), is within 50 ps of ngspice.
* Behavior 1 (open cable): RXD stays 1 for the whole run and the receiver sees VID >= +200 mV
  (the AM26C32 worst-case VIT+, SLLS104M 5.6).
* Behavior 2 (no 120 ohm): the RX differential overshoots its settled level by >= 10 % without
  the terminator and by <= 5 % with it.
* Behavior 3 (long cable, high baud): with the lossy cable, eye height falls as length grows at
  every baud rate, and at the longest cable and highest baud the eye is closed: opening below
  0.4 V (the +/-200 mV receiver window) or bit errors.

Usage:
  python validation/m1_gate.py compare|behavior|sweep|report|all [--run-id ID] [--quick]
Outputs go to validation/runs/M1-RS422-channel/<run id>/ and the run note to
vault/Milestones/M1-RS422-channel/Runs/. Never edit those by hand; rerun this script.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# before numpy loads (matplotlib imports it): see lesson "Threaded BLAS stalls small solves"
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import matplotlib

matplotlib.use("Agg")
import itertools

import matplotlib.pyplot as plt
import numpy as np

from quirket.boards.rs422 import make_channel
from quirket.compare import edge_errors, plain_error, tube_error
from quirket.digital import bit_errors

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M1-RS422-channel"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M1-RS422-channel" / "Runs"

V_TOL = 0.01
T_TOL = 50e-12
NG_OPTIONS = "reltol=1e-5 abstol=1e-12 vntol=1e-8 rshunt=1e12"
Q_RELTOL = 1e-5
CASES = [(10.0, 115_200), (10.0, 1_000_000), (100.0, 115_200), (100.0, 1_000_000)]
MODELS = ["lossless", "lossy"]
N_BYTES = 16
# ngspice's T line keeps its whole history; with 20 sections and a 1 ns step a 16-byte
# lossy 100 m run at 115.2 kbit/s ran over 2 h without finishing, so that case compares 4 bytes.
N_BYTES_LONG_LOSSY = 4
NETS = ["TXA", "TXB", "RXA", "RXB"]


def commit() -> str:
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def stop_time(length, baud, n_bytes):
    return (2 + 10 * n_bytes + 3) / baud + 3 * length * 5.05e-9


def run_case(length, baud, model, n_bytes=N_BYTES, **kw):
    c = make_channel(length, baud, n_bytes=n_bytes, cable_model=model, **kw)
    stop = stop_time(length, baud, n_bytes)
    t0 = time.time()
    r = c.run(stop, reltol=Q_RELTOL)
    return c, r, stop, time.time() - t0


# --------------------------------------------------------------------------------------------
def compare(out: Path, quick=False):
    from quirket.io import ngspice

    path = out / "compare.json"
    rows = json.loads(path.read_text()) if path.exists() else []
    done = {(r_["model"], r_["length_m"], r_["baud"]) for r_ in rows}
    cases = CASES[:1] if quick else CASES
    models = MODELS[:1] if quick else MODELS
    for model in models:
        for length, baud in cases:
            if (model, length, baud) in done:
                continue  # resume: keep rows already written by this run id
            nb = N_BYTES_LONG_LOSSY if (model == "lossy" and length >= 100) else N_BYTES
            c, r, stop, t_q = run_case(length, baud, model, n_bytes=nb)
            net = c.spice(title=f"rs422 {model} {length} m {baud} bit/s", stop=stop,
                          options=NG_OPTIONS, maxstep=ng_maxstep(c), save=NETS)
            tag = f"{model}_{int(length)}m_{int(baud)}"
            (out / f"{tag}.cir").write_text(net)
            t0 = time.time()
            ref = ngspice.run(net)
            t_ng = time.time() - t0
            row = {"model": model, "length_m": length, "baud": baud, "n_bytes": nb,
                   "t_quirket_s": t_q,
                   "t_ngspice_s": t_ng, "steps": r.stats["steps"],
                   "late_events": r.stats["late_events"], "nets": {}}
            ok = True
            for n in NETS:
                q, g = r.v(n), ref[n.lower()]
                pp = g.max - g.min
                te = tube_error(q, g, T_TOL)
                row["nets"][n] = {"pp_V": pp, "tube_err_V": te, "tube_err_rel": te / pp,
                                  "plain_err_V": plain_error(q, g)}
                ok &= te / pp <= V_TOL
            edges = {}
            for label, (p, m) in {"TX diff 0 V": ("TXA", "TXB"),
                                  "RX diff 0 V": ("RXA", "RXB")}.items():
                q = r.v(p) - r.v(m)
                g = ref[p.lower()] - ref[m.lower()]
                e, nr, nt = edge_errors(q, g, 0.0, min_sep=20e-9)
                edges[label] = {"max_dt_s": e, "n_ref": nr, "n_test": nt}
                ok &= e <= T_TOL
            # receiver decision times: Quirket's interpolated watch events vs ngspice threshold
            # crossings with the same hysteresis state machine
            w = r.watches[0]
            q_t = np.array([t for t, _ in w.crossings[1:]])
            g = ref["rxa"] - ref["rxb"]
            g_t = hysteresis_times(g, w.high, w.low, w.crossings[0][1])
            if len(q_t) == len(g_t) and len(q_t):
                e = float(np.max(np.abs(q_t - g_t)))
            else:
                e = float("inf") if len(q_t) != len(g_t) else 0.0
            edges["receiver threshold"] = {"max_dt_s": e, "n_ref": len(g_t), "n_test": len(q_t)}
            ok &= e <= T_TOL
            row["edges"] = edges
            tx, rx = r.block("TX"), r.block("RX")
            errs, nbits = bit_errors(tx.data, bytes(rx.received))
            row["bit_errors"], row["bits"] = errs, nbits
            row["pass"] = bool(ok)
            rows.append(row)
            path.write_text(json.dumps(rows, indent=1))
            plot_compare(out / f"compare_{tag}.png", r, ref, baud, tag)
            print(json.dumps({k: row[k] for k in ("model", "length_m", "baud", "pass")}),
                  flush=True)
    return rows


def ng_maxstep(c):
    """ngspice's T line interpolates its history linearly between its own time points, so its
    delays drift by ~160 ps at a 25 ns step (TD / 2). 1 ns keeps it within ~15 ps of the
    converged answer (vault lesson "ngspice T line needs a small max step")."""
    from quirket.core.elements import TLine

    tds = [e.td for e in c._elements if isinstance(e, TLine)]
    return min([1e-9] + [td / 2 for td in tds])


def hysteresis_times(w, high, low, state):
    out = []
    y, t = w.y, w.t
    for k in range(1, len(y)):
        if state != 1 and y[k] > high:
            out.append(t[k - 1] + (t[k] - t[k - 1]) * (high - y[k - 1]) / (y[k] - y[k - 1]))
            state = 1
        elif state != 0 and y[k] < low:
            out.append(t[k - 1] + (t[k] - t[k - 1]) * (low - y[k - 1]) / (y[k] - y[k - 1]))
            state = 0
    return np.array(out)


def plot_compare(path, r, ref, baud, tag):
    q = r.v("RXA") - r.v("RXB")
    g = ref["rxa"] - ref["rxb"]
    ui = 1 / baud
    t0 = r.block("TX").bits[0][0]
    t1 = t0 + 14 * ui
    fig, ax = plt.subplots(2, 1, figsize=(9, 5.5), sharex=True)
    qq, gg = q.window(t0, t1), g.window(t0, t1)
    ax[0].plot(gg.t * 1e6, gg.y, lw=2.5, alpha=0.45, label="ngspice")
    ax[0].plot(qq.t * 1e6, qq.y, lw=1, label="Quirket")
    ax[0].set_ylabel("RXA - RXB (V)")
    ax[0].legend(loc="upper right")
    ax[0].set_title(f"RS422 channel {tag}: receiver differential")
    tt = gg.t
    ax[1].plot(tt * 1e6, (q.at(tt) - gg.y) * 1e3, lw=0.8)
    ax[1].set_ylabel("Quirket - ngspice (mV)")
    ax[1].set_xlabel("time (us)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# --------------------------------------------------------------------------------------------
def behavior(out: Path, quick=False):
    res = {}
    # 1. open cable: driver toggles, cable disconnected, receiver must idle high
    c, r, stop, _ = run_case(10.0, 115_200, "lossless", n_bytes=4, cable_connected=False)
    vid = r.v("RXA") - r.v("RXB")
    rxd = r.d("RXD")
    levels = [lv for _, lv in rxd.events]
    res["open_cable"] = {"rxd_levels": levels, "vid_min_V": vid.min, "vid_max_V": vid.max,
                         "pass": bool(all(lv == 1 for lv in levels) and vid.min >= 0.2)}
    # 2. terminator removed: reflections
    res["termination"] = []
    for length in (10.0, 100.0):
        rows = {}
        fig, ax = plt.subplots(figsize=(9, 3.6))
        for term in (True, False):
            # one 0x00 byte: start bit plus eight zeros hold the line low for 9 UI, long enough
            # for the 100 m line's reflections (round trip ~1 us) to settle
            c = make_channel(length, 1_000_000, data=b"\x00", terminated=term)
            stop = stop_time(length, 1_000_000, 1) + 2e-6
            r = c.run(stop, reltol=Q_RELTOL)
            v = r.v("RXA") - r.v("RXB")
            tx = r.block("TX")
            t_edge = tx.bits[0][0]
            td = length * 5.05e-9
            win = v.window(t_edge, t_edge + 9e-6 + td)
            settled = v.at(t_edge + 9e-6 + td - 50e-9)
            peak = win.min if settled < 0 else win.max
            over = (peak - settled) / abs(settled)
            rows["terminated" if term else "open"] = {
                "settled_V": settled, "peak_V": peak, "overshoot": abs(over)}
            ww = v.window(t_edge - 0.2e-6, t_edge + 9e-6 + td)
            ax.plot((ww.t - t_edge) * 1e6, ww.y, label=("with" if term else "without") + " 120 ohm")
        ax.set_xlabel("time from start bit (us)")
        ax.set_ylabel("RXA - RXB (V)")
        ax.set_title(f"{int(length)} m cable, 1 Mbit/s: terminator in and out")
        ax.legend()
        fig.tight_layout()
        fig.savefig(out / f"termination_{int(length)}m.png", dpi=110)
        plt.close(fig)
        ok = rows["open"]["overshoot"] >= 0.10 and rows["terminated"]["overshoot"] <= 0.05
        res["termination"].append({"length_m": length, **rows, "pass": bool(ok)})
    res["pass"] = bool(res["open_cable"]["pass"] and all(x["pass"] for x in res["termination"]))
    (out / "behavior.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({"open_cable": res["open_cable"]["pass"],
                      "termination": [x["pass"] for x in res["termination"]]}), flush=True)
    return res


# --------------------------------------------------------------------------------------------
SWEEP_LEN = [10.0, 100.0, 300.0, 1000.0]
SWEEP_BAUD = [115_200, 1_000_000, 10_000_000]


def _sweep_point(args):
    length, baud, out = args
    _c, r, _stop, t_q = run_case(length, baud, "lossy", n_bytes=8)
    tx, rx = r.block("TX"), r.block("RX")
    v = r.v("RXA") - r.v("RXB")
    np.savez_compressed(out / f"sweep_{int(length)}m_{int(baud)}.npz", t=v.t, v=v.y,
                        bits=np.array(tx.bits), received=np.frombuffer(bytes(rx.received),
                                                                         dtype=np.uint8))
    errs, nbits = bit_errors(tx.data, bytes(rx.received))
    return {"length_m": length, "baud": baud, "bit_errors": errs, "bits": nbits,
            "t_quirket_s": t_q, "steps": r.stats["steps"]}


def sweep(out: Path, quick=False, reuse=False):
    from multiprocessing import Pool

    from quirket.core.waveform import Eye, Waveform

    lengths = [SWEEP_LEN[0], SWEEP_LEN[-1]] if quick else SWEEP_LEN
    points = [(length, baud, out) for baud in SWEEP_BAUD for length in lengths]
    if reuse and (out / "sweep_runs.json").exists():
        runs = json.loads((out / "sweep_runs.json").read_text())
    else:
        # longest first so the pool finishes together
        order = sorted(points, key=lambda p: -p[0] * (1 + 1e-6 * p[1]))
        with Pool(3) as pool:
            done = pool.map(_sweep_point, order, chunksize=1)
        runs = sorted(done, key=lambda x: (x["baud"], x["length_m"]))
        (out / "sweep_runs.json").write_text(json.dumps(runs, indent=1))
    rows = []
    eyes = {}
    for run in runs:
        length, baud = run["length_m"], run["baud"]
        d = np.load(out / f"sweep_{int(length)}m_{int(baud)}.npz")
        bits = [(float(t), int(b)) for t, b in d["bits"]]
        e = Eye(Waveform(d["t"], d["v"]), 1 / baud, bits=bits)
        row = {**run, "eye_height_V": e.height, "eye_width_ui_at_0.4V": e.width(0.4),
               "delay_s": e.delay}
        rows.append(row)
        eyes[(length, baud)] = e
        print(json.dumps(row), flush=True)
    # eye grid plot
    fig, axs = plt.subplots(len(SWEEP_BAUD), len(lengths), figsize=(3.2 * len(lengths), 7.5),
                            squeeze=False)
    for i, baud in enumerate(SWEEP_BAUD):
        for j, length in enumerate(lengths):
            e = eyes[(length, baud)]
            ax = axs[i][j]
            e.plot(ax=ax)
            ax.set_title(f"{int(length)} m, {baud / 1e6:g} Mbit/s\nheight {e.height:.2f} V",
                         fontsize=8)
            ax.tick_params(labelsize=7)
            ax.set_xlabel("")
            ax.set_ylabel("")
    fig.suptitle("Receiver eye (RXA - RXB), lossy 24 AWG cable")
    fig.tight_layout()
    fig.savefig(out / "eye_grid.png", dpi=110)
    plt.close(fig)
    checks = []
    for baud in SWEEP_BAUD:
        h = [x["eye_height_V"] for x in rows if x["baud"] == baud]
        checks.append({"baud": baud, "heights": h,
                       "monotonic": bool(all(a > b for a, b in itertools.pairwise(h)))})
    worst = next(x for x in rows if x["baud"] == SWEEP_BAUD[-1] and x["length_m"] == lengths[-1])
    closed = worst["eye_height_V"] < 0.4 or worst["bit_errors"] > 0
    res = {"rows": rows, "monotonic": checks, "worst": worst, "closed": bool(closed),
           "pass": bool(closed and all(c["monotonic"] for c in checks))}
    (out / "sweep.json").write_text(json.dumps(res, indent=1))
    return res


# --------------------------------------------------------------------------------------------
def report(out: Path, run_id: str):
    meta = json.loads((out / "meta.json").read_text())
    comp = json.loads((out / "compare.json").read_text()) if (out / "compare.json").exists() else []
    beh = json.loads((out / "behavior.json").read_text()) if (out / "behavior.json").exists() \
        else None
    swp = json.loads((out / "sweep.json").read_text()) if (out / "sweep.json").exists() else None
    ok_c = bool(comp) and all(r["pass"] for r in comp)
    ok = ok_c and beh and beh["pass"] and swp and swp["pass"]
    lines = [
        "---", "milestone: M1-RS422-channel", f"run_id: {run_id}", f"commit: {meta['commit']}",
        f"result: {'pass' if ok else 'fail'}", "---",
        f"# Run {run_id}: does one RS422 channel pass the M1 gate?", "",
        "> Generated by `validation/m1_gate.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does Quirket match ngspice on the same channel netlist within 1 % and "
        "50 ps, and does the channel show the three expected behaviors?"),
        (f"- **Setup:** `validation/m1_gate.py`, data in `validation/runs/M1-RS422-channel/{run_id}/`."
        f" {N_BYTES} PRBS-7 bytes, 8N1 ({N_BYTES_LONG_LOSSY} for lossy 100 m). Quirket reltol {Q_RELTOL:g}; ngspice `{NG_OPTIONS}`."),
        (f"- **Reference:** {meta['ngspice']} via InSpice, same netlist written by "
        "`Circuit.spice()` (driver as PWL-controlled B-source output stage, receiver as R/C)."),
        ("- **Tolerance (stated before the run):** tube error <= 1 % of ngspice p-p with a +/-50 ps "
        "slide on TXA, TXB, RXA, RXB; TX/RX differential 0 V crossings and receiver threshold "
        "crossings within 50 ps. Behavior checks as in the script docstring."),
        f"- **Commit:** {meta['commit']}", "", "## ngspice comparison", "",
        ("| cable | length | baud | bytes | worst V err (% p-p) | worst edge err (ps) | bit errors | "
        "Quirket s | ngspice s | pass |"), "|---|---|---|---|---|---|---|---|---|---|"]
    for r in comp:
        v = max(x["tube_err_rel"] for x in r["nets"].values()) * 100
        e = max(x["max_dt_s"] for x in r["edges"].values()) * 1e12
        lines.append(f"| {r['model']} | {r['length_m']:g} m | {r['baud']:g} | "
                     f"{r.get('n_bytes', N_BYTES)} | {v:.3f} | {e:.1f} | "
                     f"{r['bit_errors']}/{r['bits']} | {r['t_quirket_s']:.1f} | "
                     f"{r['t_ngspice_s']:.1f} | {'yes' if r['pass'] else 'NO'} |")
    lines += ["", "Plots: `compare_<cable>_<length>m_<baud>.png`.", ""]
    if beh:
        oc = beh["open_cable"]
        lines += ["## Behavior checks", "",
                  (f"- **Check 1, open cable idles high:** RXD levels {oc['rxd_levels']}, receiver VID "
                  f"{oc['vid_min_V']:.3f} V (needs >= 0.200 V). "
                  f"{'pass' if oc['pass'] else 'FAIL'}.")]
        for t in beh["termination"]:
            lines.append(
                f"- **Check 2, no terminator, {t['length_m']:g} m:** overshoot "
                f"{t['open']['overshoot'] * 100:.1f} % without 120 ohm, "
                f"{t['terminated']['overshoot'] * 100:.1f} % with it. "
                f"{'pass' if t['pass'] else 'FAIL'}. Plot `termination_{int(t['length_m'])}m.png`.")
    if swp:
        lines += [("- **Check 3, long cable at high baud closes the eye** (lossy cable): "
                  f"{'pass' if swp['pass'] else 'FAIL'}. Plot `eye_grid.png`."), "",
                  "| length | baud | eye height (V) | width at 0.4 V (UI) | bit errors |",
                  "|---|---|---|---|---|"]
        for r in swp["rows"]:
            lines.append(f"| {r['length_m']:g} m | {r['baud']:g} | {r['eye_height_V']:.3f} | "
                         f"{r['eye_width_ui_at_0.4V']:.2f} | {r['bit_errors']}/{r['bits']} |")
    lines += ["", "## Verdict and next step", "",
              ("Gate passed: every comparison within tolerance and all three behavior checks "
               "pass." if ok else "Gate not passed; see the rows marked NO / FAIL.")]
    text = "\n".join(lines) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["compare", "behavior", "sweep", "report", "all"])
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m1-gate")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--reuse", action="store_true", help="sweep: re-measure saved waveforms")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    meta_path = out / "meta.json"
    if not meta_path.exists() or a.what in ("compare", "all"):
        from quirket.io import ngspice

        meta_path.write_text(json.dumps({"commit": commit(), "ngspice": ngspice.version(),
                                         "python": sys.version.split()[0],
                                         "date": dt.datetime.now(dt.UTC).isoformat()}))
    if a.what in ("compare", "all"):
        compare(out, a.quick)
    if a.what in ("behavior", "all"):
        behavior(out, a.quick)
    if a.what in ("sweep", "all"):
        sweep(out, a.quick, reuse=a.reuse)
    if a.what in ("report", "all"):
        report(out, a.run_id)


if __name__ == "__main__":
    main()
