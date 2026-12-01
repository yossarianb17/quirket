"""M6 stage A checks: networks, Touchstone, AC / S-parameter analysis and line models.

Each check compares Quirket with a reference at a tolerance stated here, before the run:

A1 conversions   S<->Z, S<->Y, S<->ABCD, renormalisation on random 2-, 3- and 4-ports with
                 unequal port references, vs scikit-rf: max |difference| <= 1e-9.
A2 touchstone    every .sNp file bundled with scikit-rf read by Quirket equals scikit-rf's
                 reading (<= 1e-12); Quirket's written files read back by scikit-rf (<= 1e-9),
                 v1 and v2 (unequal references).
A3 ideal line    the transient engine's TLine element in an S-parameter sweep vs the closed-form
                 lossless line, and a quarter-wave transformer (100 ohm load through 70.71 ohm)
                 vs its analytic S11: max |dS| <= 1e-9.
A4 ngspice AC    biased diode (small signal), coupling C, LC ladder and a 75 ohm T line: node
                 voltages for a 1 A AC injection vs ngspice .ac: max |dV| <= 1e-4 of the peak.
A5 RLGC line     line model vs scikit-rf DistributedCircuit, and the LossyLine block in a circuit
                 vs the model's own S: max |dS| <= 1e-9.
A6 microstrip    vs scikit-rf MLine in Qucs compatibility mode (Hammerstad-Jensen,
                 Kirschning-Jansen, the same published equations), four substrates, 10 MHz to
                 20 GHz: Z0 and ereff within 1e-6 relative; lossless S (50 mm) within 1e-6.
                 Conductor and dielectric attenuation vs the default mode (which, like Quirket,
                 evaluates loss with the dispersed Z0 and ereff) within 3 %. Reported: Z0 and
                 ereff vs scikit-rf's default mode (it feeds the thickness-corrected width to the
                 dispersion formulas), and lossy S (scikit-rf keeps Zc real apart from tan d).
A7 microstrip    vs Pozar, Microwave Engineering 4th ed., Example 3.7 (er 2.2, d 1.27 mm,
                 W/d 3.081: Z0 50 ohm, ereff 1.87): within 1 %.
A8 S-param block a circuit holding a Touchstone block reproduces the file (<= 1e-12); two blocks
                 in cascade vs scikit-rf cascade (<= 1e-9); a 3-port block (<= 1e-12). Run with
                 gmin = 0: the default 1e-12 S node leak alone moves S by about z0 * gmin.

Usage: python validation/m6_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import subprocess
import tempfile
import warnings
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np

from quirket import Circuit
from quirket.blocks import Capacitor, Diode, Inductor, Resistor, VSource
from quirket.core.block import Analog, Block
from quirket.io import ngspice
from quirket.rf import RLGC, LossyLine, Microstrip, SParams, lines, touchstone
from quirket.rf import network as qn

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M6-rf"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M6-rf" / "Runs"


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def _skrf():
    import skrf

    return skrf


def _snet(f, s, z0):
    rf = _skrf()
    return rf.Network(frequency=rf.Frequency.from_f(f, unit="hz"), s=s, z0=z0)


class _T(Block):
    a = Analog()
    b = Analog()

    def __init__(self, name, z0, td, **kw):
        super().__init__(name, **kw)
        self.z0, self.td = z0, td

    def build(self, b):
        b.tline(self.a, "GND", self.b, "GND", self.z0, self.td, name=self.name)


def check(name, worst, tol, **extra):
    return {"check": name, "worst": float(worst), "tol": tol, "pass": bool(worst <= tol), **extra}


# A1 ----------------------------------------------------------------------------------------------
def a1():
    rng = np.random.default_rng(6)
    worst = 0.0
    for n, z0 in ((2, [50.0, 75.0]), (3, [50.0, 75.0, 30.0]), (4, [50.0, 25.0, 100.0, 50.0])):
        f = np.linspace(1e8, 1e10, 7)
        s = 0.35 * (rng.normal(size=(7, n, n)) + 1j * rng.normal(size=(7, n, n)))
        ref = _snet(f, s, z0)
        worst = max(worst, np.abs(qn.s2z(s, z0) - ref.z).max() / np.abs(ref.z).max(),
                    np.abs(qn.s2y(s, z0) - ref.y).max() / np.abs(ref.y).max(),
                    np.abs(qn.z2s(ref.z, z0) - s).max(), np.abs(qn.y2s(ref.y, z0) - s).max())
        r2 = ref.copy()
        r2.renormalize(50.0)
        worst = max(worst, np.abs(qn.renormalize_s(s, z0, 50.0) - r2.s).max())
        if n == 2:
            worst = max(worst, np.abs(qn.s2abcd(s, z0) - ref.a).max() / np.abs(ref.a).max(),
                        np.abs(qn.abcd2s(ref.a, z0) - s).max())
    return check("A1 conversions vs scikit-rf (relative to the largest entry)", worst, 1e-9)


# A2 ----------------------------------------------------------------------------------------------
def a2():
    rf = _skrf()
    data = Path(rf.data.__file__).parent
    files = sorted(glob.glob(str(data / "*.s*p")))
    w_read = w_rt = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        for p in files:
            q, r = touchstone.read(p), rf.Network(p)
            w_read = max(w_read, np.abs(q.s - r.s).max(), np.abs(q.f - r.f).max() / q.f.max())
            for fmt in ("ri", "ma", "db"):
                out = Path(tmp) / f"x{Path(p).suffix}"
                touchstone.write(q, out, fmt=fmt, unit="ghz")
                w_rt = max(w_rt, np.abs(rf.Network(str(out)).s - q.s).max())
        net = touchstone.read(data / "ntwk1.s2p").renormalized([50.0, 75.0])
        out = Path(tmp) / "v2.s2p"
        touchstone.write(net, out)
        back = rf.Network(str(out))
        w_rt = max(w_rt, np.abs(back.s - net.s).max(), np.abs(back.z0[0] - net.z0).max())
        w_rt = max(w_rt, np.abs(touchstone.read(out).s - net.s).max())
    return [check(f"A2 Touchstone read, {len(files)} scikit-rf files", w_read, 1e-12),
            check("A2 Touchstone write (RI/MA/DB, v1 and v2) read by scikit-rf", w_rt, 1e-9)]


# A3 ----------------------------------------------------------------------------------------------
def a3():
    f = np.linspace(1e6, 6e9, 301)
    c = Circuit("tline")
    c.add(_T("T1", 75.0, 0.37e-9, a="P1", b="P2"))
    q = c.sparams(f, ["P1", "P2"])
    ref = lines.ideal(f, 75.0, delay=0.37e-9)
    w1 = np.abs(q.s - ref.s).max()
    f0 = 1e9
    zt = np.sqrt(50.0 * 100.0)
    c = Circuit("qwt")
    c.add(_T("T1", zt, 0.25 / f0, a="P1", b="L"))
    c.add(Resistor("RL", "L", "GND", 100.0))
    fq = np.linspace(0.5e9, 1.5e9, 101)
    s11 = c.sparams(fq, ["P1"]).s[:, 0, 0]
    zin = zt * (100.0 + 1j * zt * np.tan(np.pi / 2 * fq / f0)) / (zt + 1j * 100.0
                                                                  * np.tan(np.pi / 2 * fq / f0))
    s11_ref = (zin - 50.0) / (zin + 50.0)
    w2 = max(np.abs(s11 - s11_ref).max(), abs(s11[50]))
    return [check("A3 TLine element S vs closed-form lossless line", w1, 1e-9),
            check("A3 quarter-wave transformer S11 vs analytic (and |S11(f0)|)", w2, 1e-9)]


# A4 ----------------------------------------------------------------------------------------------
def a4_circuit():
    c = Circuit("ac_bench")
    c.add(VSource("VB", "VCC", "GND", dc=3.0))
    c.add(Resistor("RB", "VCC", "D1", 1e3))
    c.add(Diode("D1", "D1", "GND", i_s=1e-14))
    c.add(Capacitor("CC", "D1", "IN", 1e-9))
    c.add(Resistor("RS", "IN", "GND", 50.0))
    c.add(Inductor("L1", "IN", "M", 10e-9))
    c.add(Capacitor("C1", "M", "GND", 4e-12))
    c.add(Inductor("L2", "M", "X", 10e-9))
    c.add(_T("T1", 75.0, 0.37e-9, a="X", b="OUT"))
    c.add(Resistor("RL", "OUT", "GND", 50.0))
    return c


def a4():
    if not ngspice.available():
        return [check("A4 AC vs ngspice (ngspice not installed)", np.inf, 1e-4)]
    n_pts, f1, f2 = 301, 1e6, 3e9
    f = np.linspace(f1, f2, n_pts)
    c = a4_circuit()
    r = c.ac(f, {"IN": 1.0})
    net = c.spice().replace(
        ".end", f"Iac 0 IN DC 0 AC 1\n.options temp=26.85 tnom=26.85\n"
                f".ac lin {n_pts} {f1:g} {f2:g}\n.end")
    fs, d = ngspice.run_ac(net)
    worst = 0.0
    curves = {}
    for n in ("D1", "IN", "M", "X", "OUT"):
        ref = d[n.lower()]
        worst = max(worst, np.abs(r.v(n) - ref).max() / np.abs(ref).max())
        curves[n] = (r.v(n), ref)
    worst = max(worst, np.abs(fs - f).max() / f2)
    return [check(f"A4 AC node voltages vs ngspice {ngspice.version()} (relative to peak); "
                  f"diode bias {r.op('D1'):.4f} V", worst, 1e-4, plot=(f, curves))]


# A5 ----------------------------------------------------------------------------------------------
def a5():
    from skrf.media import DistributedCircuit

    rf = _skrf()
    f = np.linspace(1e6, 20e9, 401)
    m = RLGC(r=5.0, l=300e-9, g=1e-4, c=110e-12)
    dcm = DistributedCircuit(rf.Frequency.from_f(f, unit="hz"), C=110e-12, L=300e-9, R=5.0,
                             G=1e-4, z0_port=50)
    w1 = np.abs(m.network(f, 0.3).s - dcm.line(0.3, "m").s).max()
    m2 = RLGC(r=2.0, l=250e-9, c=100e-12, r_skin=1e-4, tan_d=0.02)
    c = Circuit("lossy")
    c.add(LossyLine("TL1", p1="P1", n1="GND", p2="P2", n2="GND", length=0.25, r=2.0, l=250e-9,
                    c=100e-12, r_skin=1e-4, tan_d=0.02))
    w2 = np.abs(c.sparams(f, ["P1", "P2"]).s - m2.network(f, 0.25).s).max()
    return [check("A5 RLGC line vs scikit-rf DistributedCircuit", w1, 1e-9),
            check("A5 LossyLine block in a circuit vs RLGC model (skin effect, tan d)", w2, 1e-9)]


# A6 ----------------------------------------------------------------------------------------------
SUBSTRATES = [  # w, h, er, t, tan_d, rough: FR-4, alumina, PTFE, thin core
    (3.0e-3, 1.6e-3, 4.4, 35e-6, 0.02, 0.0),
    (0.2e-3, 0.5e-3, 9.8, 5e-6, 1e-3, 1e-6),
    (5.0e-3, 0.25e-3, 2.2, 0.0, 9e-4, 0.0),
    (0.3e-3, 0.1e-3, 3.5, 18e-6, 4e-3, 0.5e-6),
]


def a6():
    from skrf.media import MLine

    rf = _skrf()
    f = np.linspace(10e6, 20e9, 400)
    fr = rf.Frequency.from_f(f, unit="hz")
    wz = wz_def = wl = ws = wlossy = 0.0
    plot = None
    common = {"model": "hammerstadjensen", "disp": "kirschningjansen",
              "diel": "frequencyinvariant", "z0_port": 50}
    for w, h, er, t, tand, rough in SUBSTRATES:
        q = Microstrip(w, h, er, t, tand, rough=rough)
        q0 = Microstrip(w, h, er, t, 0.0, rho=1e-30)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ref0 = MLine(fr, w=w, h=h, t=t, ep_r=er, tand=0.0, rho=1e-30, rough=0.0,
                         compatibility_mode="qucs", **common)
            ref_def = MLine(fr, w=w, h=h, t=t, ep_r=er, tand=tand, rough=rough, **common)
            s_ref = ref_def.line(0.05, "m").s
            s_ref0 = ref0.line(0.05, "m").s
        wz = max(wz, np.abs(q.z0(f) / ref0.z0_characteristic.real - 1).max(),
                 np.abs(q.eps_eff(f) / ref0.ep_reff_f.real - 1).max())
        wz_def = max(wz_def, np.abs(q.z0(f) / ref_def.z0_characteristic.real - 1).max(),
                     np.abs(q.eps_eff(f) / ref_def.ep_reff_f.real - 1).max())  # tan d makes it complex
        if t > 0:  # scikit-rf has no conductor loss for a zero-thickness strip
            wl = max(wl, np.abs(q.alpha_c(f) / ref_def.alpha_conductor - 1).max())
        wl = max(wl, np.abs(q.alpha_d(f) / ref_def.alpha_dielectric - 1).max())
        ws = max(ws, np.abs(q0.network(f, 0.05).s - s_ref0).max())
        s_q = q.network(f, 0.05).s
        if t > 0:
            wlossy = max(wlossy, np.abs(s_q - s_ref).max())
        if plot is None:
            plot = (f, s_q[:, 1, 0], s_ref[:, 1, 0], s_q[:, 0, 0], s_ref[:, 0, 0])
    return [check("A6 microstrip Z0 and ereff vs scikit-rf MLine, Qucs mode (relative)", wz, 1e-6),
            check("A6 microstrip lossless S, 50 mm, Qucs mode", ws, 1e-6),
            check("A6 microstrip conductor and dielectric attenuation (relative)", wl, 3e-2),
            {"check": "A6 microstrip Z0 and ereff vs scikit-rf default mode (reported)",
             "worst": float(wz_def), "tol": None, "pass": True},
            {"check": "A6 microstrip lossy S, 50 mm (reported, not gated)", "worst": float(wlossy),
             "tol": None, "pass": True, "plot": plot}]


# A7 ----------------------------------------------------------------------------------------------
def a7():
    d = 1.27e-3
    q = Microstrip(3.081 * d, d, 2.2)
    z, e = q.static()
    worst = max(abs(z / 50.0 - 1), abs(e / 1.87 - 1))
    return [check(f"A7 Pozar Ex. 3.7: Z0 {z:.3f} ohm (50), ereff {e:.4f} (1.87)", worst, 1e-2)]


# A8 ----------------------------------------------------------------------------------------------
def a8():
    rf = _skrf()
    data = Path(rf.data.__file__).parent
    net = touchstone.read(data / "ntwk1.s2p")
    c = Circuit("blk")
    c.add(SParams("N1", net, port1="P1", port2="P2"))
    w1 = np.abs(c.sparams(net.f, ["P1", "P2"], gmin=0.0).s - net.s).max()
    ring = touchstone.read(data / "ring slot.s2p")
    c = Circuit("cascade")
    c.add(SParams("A", ring, port1="P1", port2="M"))
    c.add(SParams("B", ring, port1="M", port2="P2"))
    ref = rf.Network(str(data / "ring slot.s2p"))
    w2 = np.abs(c.sparams(ring.f, ["P1", "P2"], gmin=0.0).s - (ref ** ref).s).max()
    w2 = max(w2, np.abs((ring @ ring).s - (ref ** ref).s).max())
    tee = touchstone.read(data / "tee.s3p")
    c = Circuit("tee")
    c.add(SParams("T", tee, port1="A", port2="B", port3="C"))
    w3 = np.abs(c.sparams(tee.f, ["A", "B", "C"], gmin=0.0).s - tee.s).max()
    return [check("A8 SParams block reproduces ntwk1.s2p", w1, 1e-12),
            check("A8 two SParams blocks in cascade vs scikit-rf cascade", w2, 1e-9),
            check("A8 3-port SParams block (tee.s3p)", w3, 1e-12)]


# report ------------------------------------------------------------------------------------------
def plot_all(out, results):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
    for r in results:
        p = r.pop("plot", None)
        if p is None:
            continue
        if r["check"].startswith("A4"):
            f, curves = p
            for q, ref in curves.values():
                ax[0].plot(f / 1e9, 20 * np.log10(np.abs(ref)), lw=3, alpha=0.35)
                ax[0].plot(f / 1e9, 20 * np.log10(np.abs(q)), "k--", lw=0.8)
            ax[0].set_title("A4: |V| for 1 A injection, ngspice (thick) vs Quirket (dashed)")
            ax[0].set_xlabel("GHz")
            ax[0].set_ylabel("dB V")
        else:
            f, s21, s21r, s11, s11r = p
            for y, yr, lab in ((s21, s21r, "S21"), (s11, s11r, "S11")):
                ax[1].plot(f / 1e9, 20 * np.log10(np.abs(yr)), lw=3, alpha=0.35,
                           label=f"{lab} scikit-rf")
                ax[1].plot(f / 1e9, 20 * np.log10(np.abs(y)), "k--", lw=0.8,
                           label=f"{lab} Quirket")
            ax[1].set_title("A6: 50 mm FR-4 microstrip, lossy")
            ax[1].set_xlabel("GHz")
            ax[1].set_ylabel("dB")
            ax[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6a-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    rf = _skrf()
    results = [a1(), *a2(), *a3(), *a4(), *a5(), *a6(), *a7(), *a8()]
    plot_all(out, results)
    ok = all(r["pass"] for r in results)
    resj = {"commit": commit(), "scikit_rf": rf.__version__,
            "ngspice": ngspice.version() if ngspice.available() else None,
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
        (f"# Run {run_id}: do the stage A network, Touchstone, AC and line models match their "
         "references?"), "",
        "> Generated by `validation/m6_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Are S/Z/Y/ABCD algebra, Touchstone I/O, AC and S-parameter analysis "
         "of circuits, and the ideal, RLGC and microstrip line models right?"),
        ("- **Setup:** checks A1 to A8 in `validation/m6_checks.py` (benches built in the "
         "script)."),
        (f"- **Reference:** scikit-rf {r['scikit_rf']}, {r['ngspice'] or 'ngspice (missing)'} "
         ".ac, closed-form line and quarter-wave results, Pozar Microwave Engineering 4th ed. "
         "Example 3.7."),
        ("- **Tolerance (stated before the run):** per row below, in the script's docstring."),
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass: stage A models may feed design conclusions within these "
         "tolerances. Next: stage B (S-parameter blocks and lossy lines in transient)."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
