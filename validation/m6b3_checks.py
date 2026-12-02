"""M6 stage B3 checks: envelope dynamics (``Result.rf.dynamic``) against ngspice transients.

Each check compares Quirket with a reference at a tolerance stated here, before the run. The
reference is an ngspice transient of the same circuit with the carrier (500 MHz) written out
(B source, 400 points per cycle); Quirket's envelope is turned back into the RF waveform
(``demodulate``) at ngspice's time points. Source power changes are raised-cosine edges of
6 ns (24 linear segments), so the envelope stays inside the band the element models are
fitted over (+-450 MHz, 0.9 f_c).

D1 lumped        The B1 band-pass (series LC, shunt LC, series LC, 50 ohm), source off -> 0 dBm
                 at 5 ns -> +10 dBm at 50 ns; envelope step 20 ps: max |v - v_ngspice| at every
                 node <= 1e-3 of that node's peak. Reported: the quasi-static (B1) error.
D2 S-parameter   The same filter as an S-parameter block (its own S from ``Circuit.sparams``,
   block         10 MHz to 1.5 GHz), fitted by vector fitting (tolerance 1e-4): same
                 criterion, <= 1e-3. Reported: poles and fit error.
D3 line          A 75 ohm, 1 ns lossless RLGC line (``LossyLine``) between the source and the
                 filter, so the filter's reflection comes back delayed, vs ngspice's ideal T
                 line: <= 1e-3 at every node.
D4 switch        An absorptive resistive SP2T (2 ohm on, 100 kohm off, the off throw
                 terminated in 50 ohm; per-state S from that resistor network) switching at
                 60 ns, instantly, from the filter path to a second load, vs ngspice resistors
                 and conductances set by PWL sources (1 ps edge). Envelope step 5 ps. Both
                 waveforms demodulated at the carrier over 2 cycles (4 ns) every 0.5 ns; max
                 |difference| at every node <= 2e-3 of that node's largest envelope, for
                 windows that do not hold the switching instant. (Abrupt switching leaves
                 charge on the filter's input, a baseband transient that an envelope follows
                 only with steps much shorter than 1 / f_c; demodulation at the carrier
                 compares what an envelope represents. A reflective switch, which leaves that
                 node floating, was tried first: the charge then decays over microseconds.)
D5 steady state  Long after each change, the dynamic envelope equals the quasi-static one:
                 max |dV| / |V| <= 2e-4 (D1 to D4, last 20 ns).

Usage: python validation/m6b3_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np

from quirket import Block, Circuit, Digital
from quirket.blocks import Capacitor, Inductor, Resistor
from quirket.io import ngspice
from quirket.rf.blocks import LossyLine, RFLoad, RFSource, SParams, SPnT

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M6-rf"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M6-rf" / "Runs"

FC = 500e6
FILTER = [("L1", "IN", "M1", 47e-9), ("C1", "M1", "M2", 2.2e-12),
          ("L2", "M2", "GND", 6.8e-9), ("C2", "M2", "GND", 15e-12),
          ("L3", "M2", "M3", 47e-9), ("C3", "M3", "OUT", 2.2e-12)]
NODES = ["IN", "M1", "M2", "M3", "OUT"]
STOP = 150e-9
T_STEP = 50e-9
DT = 20e-12
TS, RON, ROFF = 60e-9, 2.0, 1e5
LINE_L, LINE_C, LINE_LEN = 375e-9, 66.6667e-12, 0.2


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


def rc_edge(t0, width, a0, a1, n=24):
    """(t, dBm) points: amplitude (sqrt power, 0 dBm = 1) raised-cosine from a0 to a1."""
    out = []
    for k in range(n + 1):
        a = a0 + (a1 - a0) * (1 - np.cos(np.pi * k / n)) / 2
        out.append((t0 + width * k / n, None if a <= 0 else 20 * np.log10(a)))
    return out


PTS = [(0.0, None), *rc_edge(5e-9, 6e-9, 0.0, 1.0), *rc_edge(T_STEP, 6e-9, 1.0, 10 ** 0.5)]


def _filter(c):
    for name, a, b, v in FILTER:
        c.add((Inductor if name[0] == "L" else Capacitor)(name, a, b, v))


def _spice(env, front: list[str], extra_nodes=()):
    src = env.sources[0]
    pwl = " ".join(f"{t:.12g} {abs(src.amp(t)):.12g}" for t, _ in PTS)
    lines = ["* B3 reference", f"VENV env 0 PWL({pwl})",
             f"BSRC src 0 V = V(env)*cos(2*3.141592653589793*{FC:.12g}*time)", *front]
    for name, a, b, v in FILTER:
        lines.append(f"{name} {a} {'0' if b == 'GND' else b} {v:.12g}")
    step = 1 / (400 * FC)
    lines += ["RL OUT 0 50", ".options method=trap reltol=1e-6 abstol=1e-12 vntol=1e-9",
              f".tran {step:.6g} {STOP:.6g} 0 {step:.6g}", ".end"]
    return ngspice.run("\n".join(lines) + "\n")


def _passband_err(env, ref, nodes):
    worst, qs = 0.0, {}
    for n in nodes:
        w = ref[n.lower()]
        pk = float(np.max(np.abs(w.y)))
        worst = max(worst, float(np.max(np.abs(env.demodulate(n, w.t) - w.y))) / pk)
        qs[n] = pk
    return worst


def _steady(dyn, qs, nodes):
    worst = 0.0
    for n in nodes:
        a, b = dyn.phasor(n), qs.phasor(n)
        sel = dyn.t > STOP - 20e-9
        bi = np.interp(dyn.t[sel], qs.t, b.real) + 1j * np.interp(dyn.t[sel], qs.t, b.imag)
        worst = max(worst, float(np.max(np.abs(a[sel] - bi)) / np.max(np.abs(bi))))
    return worst


def d1_d3():
    out, curves, steady = [], {}, 0.0
    # D1 lumped
    c = Circuit("bpf")
    c.add(RFSource("SRC", out="IN_S", f=FC, p_dbm=PTS))
    c.add(Resistor("RS0", "IN_S", "IN", 1e-3))
    _filter(c)
    c.add(RFLoad("LOAD", inp="OUT"))
    r = c.run(STOP, rf_points=301)
    ref = _spice(r.rf, ["RS src IN 50.001"])
    d = r.rf.dynamic(DT)
    curves["D1"] = (ref["out"], r.rf, d)
    out.append(check("D1 lumped band-pass vs ngspice transient, every node (of peak)",
                     _passband_err(d, ref, NODES), 1e-3))
    out.append(check("D1 same, quasi-static envelope (B1), for comparison",
                     _passband_err(r.rf, ref, NODES), None))
    steady = max(steady, _steady(d, r.rf, NODES))
    # D2 the filter as an S-parameter block
    fl = Circuit("f")
    _filter(fl)
    net = fl.sparams(np.linspace(10e6, 1.5e9, 1491), ["IN", "OUT"])
    c2 = Circuit("bpf_s")
    c2.add(RFSource("SRC", out="IN_S", f=FC, p_dbm=PTS))
    c2.add(Resistor("RS0", "IN_S", "IN", 1e-3))
    c2.add(SParams("F", net, port1="IN", port2="OUT"))
    c2.add(RFLoad("LOAD", inp="OUT"))
    r2 = c2.run(STOP, rf_points=301)
    d2 = r2.rf.dynamic(DT)
    fit = next(x for x in d2.fit_report() if x["element"] == "F")
    out.append(check(f"D2 filter as an S-parameter block ({fit['poles']} poles, fit error "
                     f"{fit['fit_error']:.1e}) vs ngspice lumped, IN and OUT (of peak)",
                     _passband_err(d2, ref, ["IN", "OUT"]), 1e-3))
    steady = max(steady, _steady(d2, r2.rf, ["IN", "OUT"]))
    # D3 line in front
    c3 = Circuit("line_bpf")
    c3.add(RFSource("SRC", out="IN_S", f=FC, p_dbm=PTS))
    c3.add(Resistor("RS0", "IN_S", "A", 1e-3))
    c3.add(LossyLine("TL", p1="A", n1="GND", p2="IN", n2="GND", l=LINE_L, c=LINE_C,
                     length=LINE_LEN))
    _filter(c3)
    c3.add(RFLoad("LOAD", inp="OUT"))
    r3 = c3.run(STOP, rf_points=301)
    z0 = np.sqrt(LINE_L / LINE_C)
    td = LINE_LEN * np.sqrt(LINE_L * LINE_C)
    ref3 = _spice(r3.rf, ["RS src A 50.001", f"T1 A 0 IN 0 Z0={z0:.12g} TD={td:.12g}"])
    d3 = r3.rf.dynamic(DT)
    fit3 = next(x for x in d3.fit_report() if x["element"] == "TL")
    curves["D3"] = (ref3["out"], r3.rf, d3)
    out.append(check(f"D3 75 ohm 1 ns line ({fit3['poles']} poles) and band-pass vs ngspice T "
                     "line, every node (of peak)",
                     _passband_err(d3, ref3, ["A", *NODES]), 1e-3))
    out.append(check("D3 same, quasi-static envelope (B1), for comparison",
                     _passband_err(r3.rf, ref3, ["A", *NODES]), None))
    steady = max(steady, _steady(d3, r3.rf, ["A", *NODES]))
    return out, curves, steady


class _Flip(Block):
    a = Digital(out=True)

    async def process(self):
        self.a.set(0)
        await self.delay(TS)
        self.a.set(1)


def _sp2t(on):
    """3-port S of an absorptive resistive SP2T with throw ``on`` conducting: RON / ROFF in
    series from the common, the off throw terminated in 50 ohm."""
    c = Circuit("sp2t")
    c.add(Resistor("R1", "C", "T1", RON if on == 1 else ROFF))
    c.add(Resistor("R2", "C", "T2", RON if on == 2 else ROFF))
    off = "T2" if on == 1 else "T1"
    c.add(Resistor("RT", off, "GND", 50.0))
    return c.sparams(np.linspace(10e6, 1.5e9, 301), ["C", "T1", "T2"])


def _demod(t, v, centres, n_cyc=2):
    out = []
    for tc in centres:
        tt = np.linspace(tc - n_cyc / FC, tc, 64 * n_cyc, endpoint=False) + 0.5 / (64 * FC)
        out.append(2.0 * np.mean(np.interp(tt, t, v) * np.exp(-2j * np.pi * FC * tt)))
    return np.array(out)


def d4():
    c = Circuit("sw")
    c.add(_Flip("CTL", a="V1"))
    c.add(RFSource("SRC", out="IN_S", f=FC, p_dbm=PTS[:26]))
    c.add(Resistor("RS0", "IN_S", "SC", 1e-3))
    c.add(SPnT("SW", throws=2, controls=1, table={(0,): 1, (1,): 2}, rfc="SC", rf1="IN",
               rf2="B2", c1="V1", states={1: _sp2t(1), 2: _sp2t(2)},
               t_switch=0.0))
    _filter(c)
    c.add(RFLoad("LOAD", inp="OUT"))
    c.add(RFLoad("LD2", inp="B2"))
    r = c.run(STOP, rf_points=301)
    src = r.rf.sources[0]
    pwl = " ".join(f"{t:.12g} {abs(src.amp(t)):.12g}" for t, _ in PTS[:26])
    lines = ["* B3 switch", f"VENV env 0 PWL({pwl})",
             f"BSRC src 0 V = V(env)*cos(2*3.141592653589793*{FC:.12g}*time)",
             "RS src SC 50.001",
             f"VR1 r1 0 PWL(0 {RON} {TS} {RON} {TS + 1e-12} {ROFF})",
             f"VR2 r2 0 PWL(0 {ROFF} {TS} {ROFF} {TS + 1e-12} {RON})",
             f"VG1 g1 0 PWL(0 0 {TS} 0 {TS + 1e-12} 0.02)",
             f"VG2 g2 0 PWL(0 0.02 {TS} 0.02 {TS + 1e-12} 0)",
             "B1 SC IN I = V(SC,IN)/V(r1)", "B2 SC B2 I = V(SC,B2)/V(r2)",
             "BG1 IN 0 I = V(IN)*V(g1)", "BG2 B2 0 I = V(B2)*V(g2)", "RL2 B2 0 50"]
    for name, a, b, v in FILTER:
        lines.append(f"{name} {a} {'0' if b == 'GND' else b} {v:.12g}")
    step = 1 / (400 * FC)
    lines += ["RL OUT 0 50", ".options method=trap reltol=1e-6 abstol=1e-12 vntol=1e-9",
              f".tran {step:.6g} {STOP:.6g} 0 {step:.6g}", ".end"]
    ref = ngspice.run("\n".join(lines) + "\n")
    d = r.rf.dynamic(5e-12)
    cen = np.arange(8 / FC, STOP, 0.5e-9)
    cen = cen[(cen < TS) | (cen > TS + 4.5e-9)]
    worst, worst_qs = 0.0, 0.0
    for n in ["SC", *NODES, "B2"]:
        w = ref[n.lower()]
        a = _demod(w.t, w.y, cen)
        b = _demod(w.t, d.demodulate(n, w.t), cen)
        q = _demod(w.t, r.rf.demodulate(n, w.t), cen)
        scale = float(np.max(np.abs(a)))
        worst = max(worst, float(np.max(np.abs(a - b))) / scale)
        worst_qs = max(worst_qs, float(np.max(np.abs(a - q))) / scale)
    steady = _steady(d, r.rf, ["SC", "B2"])  # on the path that is on at the end
    return [check("D4 SP2T switching instantly from the filter to a load at 60 ns vs ngspice, "
                  "envelope at the carrier, every node (of its largest envelope)", worst, 2e-3),
            check("D4 same, quasi-static envelope (B1), for comparison", worst_qs, None)], \
        (ref["out"], r.rf, d), steady


def plot_all(out, curves):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, axs = plt.subplots(1, 3, figsize=(15, 4.2))
    for ax, (name, (w, qs, dy), (t0, t1)) in zip(
            axs, [(k, v, lim) for (k, v), lim in zip(
                curves.items(), [(45e-9, 75e-9), (0, 40e-9), (55e-9, 85e-9)], strict=True)],
            strict=True):
        cen = np.arange(t0, t1, 0.25e-9)
        # a 2-cycle demodulation window ending at c: plot it at the window centre
        ax.plot((cen - 1 / FC) * 1e9, np.abs(_demod(w.t, w.y, cen)), "k-", lw=3, alpha=0.35,
                label="ngspice (demodulated)")
        ax.plot(dy.t * 1e9, np.abs(dy.phasor("OUT")), "-", label="dynamic envelope (B3)")
        ax.plot(qs.t * 1e9, np.abs(qs.phasor("OUT")), "--", label="quasi-static (B1)")
        ax.set_xlim(t0 * 1e9, t1 * 1e9)
        ax.set_xlabel("time (ns)")
        ax.set_ylabel("|V(OUT)| (V)")
        ax.set_title({"D1": "D1: power step through the band-pass",
                      "D3": "D3: 1 ns line, then the band-pass",
                      "D4": "D4: switch away from the filter path"}[name])
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id",
                    default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6b3-dynamics")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    if not ngspice.available():
        print("ngspice not available")
        return 1
    r13, curves, st13 = d1_d3()
    r4, c4, st4 = d4()
    curves["D4"] = c4
    results = [*r13, *r4,
               check("D5 dynamic = quasi-static long after every change (relative)",
                     max(st13, st4), 2e-4)]
    plot_all(out, curves)
    ok = all(r["pass"] for r in results)
    resj = {"commit": commit(), "checks": results, "pass": ok}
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
        (f"# Run {run_id}: does the dynamic envelope follow ngspice through steps, lines and "
         "switches?"), "",
        "> Generated by `validation/m6b3_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does integrating the envelope equations (lumped parts exact, other "
         "blocks by fitted rational models, states carried across switch changes) give the RF "
         "waveform of a full transient simulation where the quasi-static envelope does not?"),
        "- **Setup:** checks D1 to D5 in `validation/m6b3_checks.py` (synthetic circuits).",
        "- **Reference:** ngspice transient with the carrier written out.",
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass: dynamic envelopes may feed design conclusions on settling, "
         "ringing and delay through switch changes, for envelopes inside the fitted band "
         "(+-0.9 f_c at most, and inside every S-parameter file's data). Not covered: "
         "baseband transients (charge left by an abrupt switch on a floating node), envelope "
         "content outside the fitted band, and nonlinear blocks (stage C1 runs on the chain, "
         "not on the circuit envelope)."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
