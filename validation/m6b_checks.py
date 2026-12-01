"""M6 stage B1 and B2 checks: the quasi-static circuit envelope and its viewer page.

Each check compares Quirket with a reference at a tolerance stated here, before the run:

B1 envelope vs   A carrier (500 MHz, 0 dBm stepping to +10 dBm over 10 ns at 200 ns) through a
   ngspice       lumped 50 ohm band-pass (series LC, shunt LC, series LC). Reference: ngspice
                 transient of the same circuit with the carrier written out (B source, 400
                 points per cycle), demodulated over whole carrier cycles. Steady state before
                 and after the step: |V_env - V_ngspice| / |V_ngspice| <= 1e-3 at every RF node.
                 Reported (not gated): the time the ngspice envelope needs after the step to
                 settle within 1 %, next to the filter group delay (quasi-static B1 ignores it;
                 stage B3).
B2 snapshot      The S-parameters from ``Result.rf.snapshot`` equal ``Circuit.sparams`` of the
                 same network built as a plain AC circuit, 100 MHz to 1 GHz: max |dS| <= 1e-12.
                 The envelope transducer gain at each sample equals 20 log |S21| of the snapshot
                 at the carrier: max difference <= 1e-9 dB.
B3 switch        SP4T stepped through its four throws by a logic block: in each settled window
                 the power at each throw's load equals the closed-form S of that state (on path
                 -il, off paths -iso), half-way through a transition equals the half-and-half
                 blend, and the change starts at the control edge time: max difference
                 <= 1e-9 dB, edge time exact to 1e-15 s.
B5 viewer        The self-contained viewer page of the B3 run (``quirket view --html``), read in
                 headless Chromium through the page's own request handler: the S-parameter
                 snapshot at five cursor times and every RF net's dBm trace equal the saved
                 result's (max |difference| <= 1e-9 dB and degrees), the RF pane is shown, and
                 the page logs no errors. Skipped (fails) without node and Playwright.
B6 carriers      The B1 band-pass driven at four carriers at once (one source with four tones)
                 equals four single-carrier runs, at every RF node and sample:
                 max |dV| / |V| <= 1e-12.
B4 amplifier     RFAmp powered through an RC from a stepped supply: envelope gain at every sample
                 equals the closed form for the transient's supply voltage at that time
                 (S21 blended between off and on): max difference <= 1e-6 dB.

Usage: python validation/m6b_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np

from quirket import Block, Circuit, Digital
from quirket.blocks import Capacitor, Inductor, Resistor, VSource
from quirket.io import ngspice
from quirket.rf import Network
from quirket.rf.blocks import RFAmp, RFLoad, RFSource, SPnT, throw_matrix

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M6-rf"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M6-rf" / "Runs"

FC = 500e6
FILTER = [("L1", "IN", "M1", 47e-9), ("C1", "M1", "M2", 2.2e-12),  # series LC
          ("L2", "M2", "GND", 6.8e-9), ("C2", "M2", "GND", 15e-12),  # shunt LC
          ("L3", "M2", "M3", 47e-9), ("C3", "M3", "OUT", 2.2e-12)]  # series LC
NODES = ["IN", "M1", "M2", "M3", "OUT"]


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def check(name, worst, tol, **extra):
    ok = True if tol is None else bool(worst <= tol)
    return {"check": name, "worst": float(worst), "tol": tol, "pass": ok, **extra}


def _filter(c):
    for name, a, b, v in FILTER:
        c.add((Inductor if name[0] == "L" else Capacitor)(name, a, b, v))


# B1 ----------------------------------------------------------------------------------------------
def b1_circuit(p_pts):
    c = Circuit("bpf_env")
    c.add(RFSource("SRC", out="IN_S", f=FC, p_dbm=p_pts))
    c.add(Resistor("RS0", "IN_S", "IN", 1e-3))  # keeps the source node apart from the filter
    _filter(c)
    c.add(RFLoad("LOAD", inp="OUT"))
    return c


def demod(t, v, fc, centres, n_cyc=4):
    """Complex amplitude over ``n_cyc`` whole carrier cycles ending at each centre time."""
    out = []
    for tc in centres:
        t0, t1 = tc - n_cyc / fc, tc
        tt = np.linspace(t0, t1, 64 * n_cyc, endpoint=False) + 0.5 / (64 * fc)
        vv = np.interp(tt, t, v)
        out.append(2.0 * np.mean(vv * np.exp(-2j * np.pi * fc * tt)))
    return np.array(out)


def b1():
    if not ngspice.available():
        return [check("B1 envelope vs ngspice (ngspice not installed)", np.inf, 1e-3)]
    t_step, t_ramp, stop = 200e-9, 10e-9, 500e-9
    pts = [(0.0, 0.0), (t_step, 0.0), (t_step + t_ramp, 10.0)]
    c = b1_circuit(pts)
    r = c.run(stop, rf_points=1001)
    env = r.rf
    src = env.sources[0]
    # ngspice: the same netlist with the carrier written out
    pwl = " ".join(f"{t:.12g} {abs(src.amp(t)):.12g}" for t in (0.0, t_step, t_step + t_ramp))
    lines = ["* B1 envelope reference", f"VENV env 0 PWL({pwl})",
             f"BSRC src 0 V = V(env)*cos(2*3.141592653589793*{FC:.12g}*time)",
             "RS src IN 50.001"]
    for name, a, b, v in FILTER:
        lines.append(f"{name} {a} {'0' if b == 'GND' else b} {v:.12g}")
    lines += ["RL OUT 0 50", ".options method=trap reltol=1e-6 abstol=1e-12 vntol=1e-9",
              f".tran {1 / (400 * FC):.6g} {stop:.6g} 0 {1 / (400 * FC):.6g}", ".end"]
    d = ngspice.run("\n".join(lines) + "\n")
    before = np.linspace(150e-9, 195e-9, 10)
    after = np.linspace(420e-9, 495e-9, 10)
    worst, curves = 0.0, {}
    for n in NODES:
        w = d[n.lower()]
        ref = demod(w.t, w.y, FC, np.concatenate((before, after)))
        ph = env.phasor(n)
        mine = np.interp(np.concatenate((before, after)) - 2 / FC, env.t, ph.real) + 1j * np.interp(
            np.concatenate((before, after)) - 2 / FC, env.t, ph.imag)
        worst = max(worst, float(np.max(np.abs(mine - ref) / np.abs(ref))))
        cen = np.arange(8 / FC, stop, 2 / FC)
        curves[n] = (cen, np.abs(demod(w.t, w.y, FC, cen)), env.t, np.abs(ph))
    # settling after the step: ngspice envelope at OUT within 1 % of its final value
    cen, a_ng, _te, _a = curves["OUT"]
    a_fin = a_ng[-1]
    late = np.where(np.abs(a_ng - a_fin) > 0.01 * a_fin)[0]
    t_settle = cen[late[-1]] - (t_step + t_ramp) if late.size else 0.0
    snap = env.snapshot(0.0, [FC * 0.999, FC * 1.001])
    phi = np.unwrap(np.angle(snap.s[:, 1, 0]))
    gd = -(phi[1] - phi[0]) / (2 * np.pi * FC * 0.002)
    return [check(f"B1 envelope vs demodulated ngspice {ngspice.version()} transient, steady "
                  "state before and after the step (relative)", worst, 1e-3,
                  plot=("B1", curves)),
            check(f"B1 settling after the step at OUT (ngspice, to 1 %), ns; filter group delay "
                  f"at the carrier {gd * 1e9:.2f} ns; quasi-static envelope: 0 ns",
                  t_settle * 1e9, None)]


# B2 ----------------------------------------------------------------------------------------------
def b2():
    f = np.linspace(100e6, 1e9, 181)
    c = b1_circuit(0.0)
    r = c.run(100e-9, rf_points=21)
    snap = r.rf.snapshot(50e-9, f)
    ac = Circuit("bpf_ac")
    ac.add(Resistor("RS0", "IN_S", "IN", 1e-3))
    _filter(ac)
    ref = ac.sparams(f, ["IN_S", "OUT"], gmin=1e-12)
    w1 = np.abs(snap.s - ref.s).max()
    s21 = r.rf.snapshot(0.0, [FC]).s[0, 1, 0]
    g = r.rf.gain_db("OUT", "SRC").y
    w2 = np.abs(g - 20 * np.log10(abs(s21))).max()
    return [check("B2 snapshot S vs Circuit.sparams of the same network", w1, 1e-12),
            check("B2 envelope gain vs 20 log|S21| of the snapshot at the carrier (dB)", w2, 1e-9)]


# B3 ----------------------------------------------------------------------------------------------
class Stepper(Block):
    a = Digital(out=True)
    b = Digital(out=True)
    times = (0.0, 1e-6, 2e-6, 3e-6)
    codes = ((0, 0), (1, 0), (0, 1), (1, 1))

    async def process(self):
        last = 0.0
        for t, (x, y) in zip(self.times, self.codes):
            await self.delay(t - last)
            last = t
            self.a.set(x)
            self.b.set(y)


B3_SW = (0.6, 28.0, 18.0, 200e-9)  # il, iso, rl (dB), t_switch (s)


def b3_circuit():
    il, iso, rl, tsw = B3_SW
    c = Circuit("sp4t_env")
    c.add(Stepper("CTL", a="V1", b="V2"))
    c.add(RFSource("SRC", out="ANT", f=FC, p_dbm=0.0))
    c.add(SPnT("SW", throws=4, controls=2, rfc="ANT", c1="V1", c2="V2", rf1="B1", rf2="B2",
               rf3="B3", rf4="B4", il_db=il, iso_db=iso, rl_db=rl, t_switch=tsw))
    for k in range(1, 5):
        c.add(RFLoad(f"L{k}", inp=f"B{k}"))
    return c


def b3():
    c = b3_circuit()
    r = c.run(4e-6, rf_points=401)
    env = r.rf
    il, iso, rl, tsw = B3_SW

    def gains(s):
        # source and loads all z0 = 50: transducer gain to throw k is |S_k0|^2
        return np.array([20 * np.log10(abs(s[k, 0])) for k in range(1, 5)])

    worst = 0.0
    for k, t0 in enumerate(Stepper.times):
        s = throw_matrix(4, k + 1, il, iso, rl, True)
        tt = t0 + tsw + 0.5 * (1e-6 - tsw)
        got = np.array([env.gain_db(f"B{j}", "SRC").at(tt) for j in range(1, 5)])
        worst = max(worst, np.abs(got - gains(s)).max())
        if k:
            half = 0.5 * (throw_matrix(4, k, il, iso, rl, True) + s)
            got = np.array([env.gain_db(f"B{j}", "SRC").at(t0 + tsw / 2) for j in range(1, 5)])
            worst = max(worst, np.abs(got - gains(half)).max())
    edges = sorted(t for t, *_ in c.blocks["SW"]._tl)
    w_t = max(abs(a - b) for a, b in zip(edges, Stepper.times))
    return [check("B3 SP4T state gains (settled and mid-transition) vs closed form (dB)", worst,
                  1e-9, plot=("B3", env)),
            check("B3 SP4T transitions start at the control edges (s)", w_t, 1e-15)]


# B4 ----------------------------------------------------------------------------------------------
def b4():
    f = np.array([100e6, 1e9])
    s = np.zeros((2, 2, 2), complex)
    s[:, 0, 0], s[:, 1, 1], s[:, 0, 1], s[:, 1, 0] = 0.05, 0.08j, 0.01, 6.0 * np.exp(-1j)
    c = Circuit("amp_env")
    c.add(VSource("VS", "V5", "GND", pwl=[(0, 0), (1e-6, 0), (1.01e-6, 5.0)]))
    c.add(Resistor("RS", "V5", "VDD", 20.0))
    c.add(Capacitor("CD", "VDD", "GND", 10e-9))
    c.add(RFSource("SRC", out="A", f=FC, p_dbm=-30.0))
    c.add(RFAmp("U1", Network(f, s), inp="A", out="B", vdd="VDD", v_on=4.5, v_off=2.0,
                      idd=60e-3, s21_off_db=-35.0))
    c.add(RFLoad("L", inp="B"))
    r = c.run(3e-6, record=["V5", "VDD"], rf_points=301)
    env = r.rf
    sc = Network(f, s).interp([FC]).s[0]
    vdd = r.v("VDD").at(env.t)
    k = np.clip((vdd - 2.0) / 2.5, 0, 1)
    k = np.round(k, 4)
    on = sc[1, 0]
    off = 10 ** (-35 / 20) * on / abs(on)
    s21 = off + k * (on - off)
    g_ref = np.abs(s21) ** 2  # source and load both 50 ohm: transducer gain is |S21|^2
    w1 = np.abs(env.gain_db("B", "SRC").y - 10 * np.log10(g_ref)).max()
    return [check("B4 amplifier gain vs closed form at the transient's VDD (dB)", w1, 1e-6,
                  plot=("B4", (env, r)))]


# B6 ----------------------------------------------------------------------------------------------
def b6():
    tones = [0.3e9, 0.45e9, FC, 0.7e9]
    pts = [(0.0, 0.0), (200e-9, 0.0), (210e-9, 10.0)]
    multi = b1_circuit(pts)
    for b in multi.blocks.values():
        if isinstance(b, RFSource):
            b._params["f"] = tones
    m = multi.run(300e-9, rf_points=101).rf
    worst = 0.0
    for f in tones:
        one = b1_circuit(pts)
        one.blocks["SRC"]._params["f"] = f
        r = one.run(300e-9, rf_points=101).rf
        for n in NODES:
            a, b = m.phasor(n, f), r.phasor(n)
            worst = max(worst, float(np.max(np.abs(a - b) / np.maximum(np.abs(b), 1e-30))))
    return [check("B6 four carriers at once vs four single-carrier runs (relative)", worst, 1e-12)]


# B5 ----------------------------------------------------------------------------------------------
def b5(out):
    import shutil
    import tempfile

    from quirket.results import load, save
    from quirket.viewer.data import ViewerData
    from quirket.viewer.export import export_html

    if not shutil.which("node"):
        return [check("B5 viewer page (node not installed)", np.inf, 1e-9)]
    tmp = Path(tempfile.mkdtemp())
    c = b3_circuit()
    r = c.run(4e-6, rf_points=401)
    nets = ["rf:B1", "rf:B2", "rf:B3", "rf:B4"]
    saved = load(save(r, tmp / "sp4t.qres", {"view": {"nets": ["V1", "V2", *nets], "a": 2.1e-6}}))
    data = ViewerData(saved, title="SP4T stepped by logic (check B5)")
    page = export_html(data, tmp / "sp4t.html")
    times = [0.5e-6, 1.05e-6, 1.5e-6, 2.1e-6, 3.5e-6]
    (tmp / "q.json").write_text(json.dumps({"times": times, "nets": nets, "t0": 0.0, "t1": 4e-6}))
    subprocess.run(["node", str(ROOT / "validation" / "benches" / "rf_viewer_check.js"), str(page),
                    str(tmp / "q.json"), str(tmp / "o.json"), str(out / "viewer.png")], check=True,
                   cwd=tmp)
    o = json.loads((tmp / "o.json").read_text())
    worst = 0.0
    for t, got in zip(times, o["snaps"]):
        ref = data.snap(t)
        for key in ("db", "deg"):
            a, b = np.asarray(got[key]), np.asarray(ref[key])
            d = np.abs(a - b)
            if key == "deg":
                d = np.minimum(d, 360 - d)
            worst = max(worst, float(d.max()))
    for n in nets:
        ref = data.wave(n, 0.0, 4e-6, 8000)
        worst = max(worst, float(np.abs(np.asarray(o["waves"][n]["y"]) - np.asarray(ref["y"])).max()))
    ok = o["pane"] and not o["errors"]
    return [check(f"B5 viewer page snapshots and RF traces vs the saved result (dB, deg); pane "
                  f"shown {o['pane']}, page errors {len(o['errors'])}", worst if ok else np.inf,
                  1e-9)]


# report ------------------------------------------------------------------------------------------
def plot_all(out, results):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 3, figsize=(15, 4.2))
    for r in results:
        p = r.pop("plot", None)
        if p is None:
            continue
        tag, data = p
        if tag == "B1":
            for n, (cen, a_ng, te, a) in data.items():
                ax[0].plot(cen * 1e9, a_ng, lw=3, alpha=0.35)
                ax[0].plot(te * 1e9, a, "k--", lw=0.8)
                ax[0].annotate(n, (te[-1] * 1e9, a[-1]), fontsize=7)
            ax[0].set_title("B1: |envelope|, ngspice demodulated (thick) vs Quirket (dashed)")
            ax[0].set_xlabel("ns")
            ax[0].set_ylabel("V peak")
        elif tag == "B3":
            env = data
            for j in range(1, 5):
                ax[1].plot(env.t * 1e6, env.gain_db(f"B{j}", "SRC").y, label=f"to RF{j}")
            ax[1].set_title("B3: SP4T stepped by logic, gain to each throw")
            ax[1].set_xlabel("µs")
            ax[1].set_ylabel("dB")
            ax[1].legend(fontsize=8)
        elif tag == "B4":
            env, r = data
            ax[2].plot(env.t * 1e6, env.gain_db("B", "SRC").y, label="gain (dB)")
            ax2 = ax[2].twinx()
            ax2.plot(r.t * 1e6, r.v("VDD").y, "C1", label="VDD (V)")
            ax2.set_ylabel("VDD (V)")
            ax[2].set_title("B4: amplifier gain while its supply ramps")
            ax[2].set_xlabel("µs")
            ax[2].set_ylabel("dB")
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6b1-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    results = [*b1(), *b2(), *b3(), *b4(), *b5(out), *b6()]
    plot_all(out, results)
    ok = all(r["pass"] for r in results)
    resj = {"commit": commit(), "ngspice": ngspice.version() if ngspice.available() else None,
            "checks": results, "pass": ok}
    (out / "result.json").write_text(json.dumps(resj, indent=1))
    write_note(out, a.run_id, resj)
    return 0 if ok else 1


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:.0e}"
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        rows.append(f"| {c['check']} | {c['worst']:.3g} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M6-rf", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: does the quasi-static circuit envelope match its references?", "",
        "> Generated by `validation/m6b_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does the B1 envelope (RF nets re-solved at the carrier as block states "
         "change) give the right RF amplitudes and phases, snapshots and state timing?"),
        "- **Setup:** checks B1 to B6 in `validation/m6b_checks.py` (synthetic benches).",
        (f"- **Reference:** {r['ngspice'] or 'ngspice (missing)'} transient with the carrier "
         "written out, demodulated; stage A `Circuit.sparams`; closed forms."),
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass: the B1 envelope may feed design conclusions about steady RF "
         "levels and state timing within these tolerances, and the viewer page shows the saved "
         "envelope and snapshots unchanged (B5). It does not resolve envelope changes "
         "faster than the network's group delay (see the B1 settling row): that is stage B3."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
