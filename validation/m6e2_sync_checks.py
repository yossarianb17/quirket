"""M6 stage E2 gate: phase noise synthesis and tracking loops against closed-form references.

QPSK, RRC alpha 0.35, 8 samples per symbol, 1 Msym/s, ideal channel unless stated. Phase noise
mask MASK (a synthetic oscillator; levels are not from a part). Tolerances, fixed before the run:

P1 synthesis      Mean of 8 Welch spectra of the generated phase vs the mask, 5 kHz to 5 MHz,
                  in twentieth-decade bands: max |dB| <= 0.5. Mean square phase vs the mask integral over the synthesis
                  grid: |rel| <= 3 %.
P2 carrier loop   Residual phase error variance with phase noise only, loop B_L = 3, 10 and
   vs phase noise 30 kHz (zeta 0.707): simulated (8 blocks) vs sum S_phi |E|^2 of the linear
                  loop: |rel| <= 5 %.
P3 frequency      Phase error after a 1 kHz carrier offset (noise-free, B_L 10 kHz) vs the
   offset         linear loop driven by the same phase ramp (closed-form E(z)):
                  max |d| <= 2 % of the peak error (the pulse's own ISI, from a run without
                  the offset, taken out); mean error over the last 1000 symbols <= 1e-4 rad
                  (second order: no steady error).
P4 carrier loop   Phase estimate variance with noise only, Es/N0 15 dB, B_L 10 kHz: vs
   vs noise       var(detector) x sum h^2 of the closed loop: |rel| <= 10 %.
P5 both loops     Gardner timing (B_L 5 kHz) and carrier (B_L 10 kHz) with a 2 kHz carrier
                  offset and a 50 ppm sample clock offset: Eb/N0 at BER 1e-3 by Monte Carlo
                  (400 errors a point) vs coherent QPSK theory: penalty <= 0.2 dB. Cycle
                  slips are counted in the BER and reported (first scratch run: one block of
                  12 slipped at 5.5 dB).
P6 phase noise    MASK + 17 dB through the carrier loop (B_L 10 kHz): Eb/N0 at BER 1e-3 by
   and BER        Monte Carlo vs QPSK with a Gaussian phase error of the predicted variance
                  (phase noise residual plus noise jitter, P2 and P4 formulas): |d| <= 0.3 dB.

Usage: python validation/m6e2_sync_checks.py [--run-id ID]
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
from scipy.signal import lfilter, welch

from quirket.comms import Link, Modem
from quirket.comms.ber import ber_theory
from quirket.comms.sync import (
    Loop,
    LoopReceiver,
    PhaseNoise,
    ber_gaussian_phase,
    pi_gains,
)

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M6-rf"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M6-rf" / "Runs"

RS, SPS = 1e6, 8
ZETA = 1 / np.sqrt(2)
FS = RS * SPS
MASK = [(1e3, -70.0), (1e4, -80.0), (1e5, -95.0), (1e6, -115.0), (1e7, -130.0)]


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


def link(n_sym=4096):
    return Link(Modem("qpsk", sps=SPS), RS, n_sym=n_sym)


def p1():
    pn = PhaseNoise(MASK)
    n, reps = 1 << 20, 8
    m = 1 << int(np.ceil(np.log2(4 * n)))
    ps, ms = [], []
    for r in range(reps):
        phi = pn.sample(n, FS, 100 + r)
        f, p = welch(phi, FS, nperseg=1 << 14, return_onesided=False)
        ps.append(p)
        ms.append(np.mean(phi ** 2))
    p = np.mean(ps, axis=0)
    sel = (np.abs(f) >= 5e3) & (np.abs(f) <= 5e6)
    # compare in twentieth-decade bands (both sidebands): single Welch bins scatter by about
    # 0.15 dB here, and the largest of ten thousand of them is a statistic, not a bias
    edges = np.geomspace(5e3, 5e6, 61)
    band = np.digitize(np.abs(f), edges)
    db = max(abs(10 * np.log10(np.mean(p[sel & (band == b)])
                               / np.mean(pn.psd(f[sel & (band == b)]))))
             for b in range(1, edges.size) if np.any(sel & (band == b)))
    expect = pn.variance(FS / m, FS / 2)
    rel = abs(np.mean(ms) / expect - 1)
    curves = {"f": f[sel & (f > 0)], "welch": p[sel & (f > 0)], "mask": pn.psd(f[sel & (f > 0)])}
    return [check("P1 generated phase spectrum vs mask, 5 kHz to 5 MHz (dB)", db, 0.5),
            check("P1 mean square phase vs mask integral (relative)", rel, 0.03,
                  rms_deg=float(np.degrees(np.sqrt(expect))))], curves


def _phase_err(rx, r, lk, skip):
    e = np.angle(r.z * np.conj(lk.sym))
    sel = rx.counted()
    sel[:skip] = False
    return e[sel]


def p2():
    pn = PhaseNoise(MASK)
    lk = link()
    worst, rows = 0.0, []
    for bn in (3e3, 10e3, 30e3):
        rx = LoopReceiver(lk, carrier=Loop(bn), phase_noise=pn)
        v = np.mean([np.mean(_phase_err(rx, rx.run(None, 200 + s), lk, 400) ** 2)
                     for s in range(8)])
        th = rx.residual_phase_var()
        rel = abs(v / th - 1)
        rows.append((bn, v, th))
        worst = max(worst, rel)
    return check("P2 carrier loop residual phase variance vs linear theory, B_L 3/10/30 kHz "
                 "(relative)", worst, 0.05,
                 rows=[[float(a), float(b), float(c)] for a, b, c in rows])


def _ez(bn_t, zeta=ZETA):
    kp, ki = pi_gains(bn_t, zeta)
    return [1.0, -2.0, 1.0], [1.0, -2.0 + kp + ki, 1.0 - kp]


def p3():
    lk = link()
    cfo, bn = 1e3, 10e3
    rx = LoopReceiver(lk, carrier=Loop(bn), cfo_hz=cfo)
    r = rx.run(None, 1)
    # the pulse's own residual ISI (about 2e-3 rad at the decisions, the same with or without
    # the offset) is taken out with a run without the offset
    e0 = np.angle(LoopReceiver(lk, carrier=Loop(bn)).run(None, 1).z * np.conj(lk.sym))
    e_sim = np.angle(r.z * np.conj(lk.sym)) - e0
    t_k = (rx.ref["idx"] - (lk.modem.h.size - 1) / 2.0) / FS
    b, a = _ez(bn / RS)
    e_lin = lfilter(b, a, 2 * np.pi * cfo * t_k)
    sel = lk._counted()
    sel[: lk.guard] = False
    sel[:2] = False
    d = np.max(np.abs(e_sim[sel] - e_lin[sel])) / np.max(np.abs(e_lin))
    final = float(abs(np.mean(e_sim[-lk.guard - 1000:-lk.guard])))
    curve = {"k": np.arange(e_sim.size)[:1500], "sim": e_sim[:1500], "lin": e_lin[:1500]}
    return [check("P3 phase error after a 1 kHz offset vs linear loop (of peak)", d, 0.02),
            check("P3 mean phase error over the last 1000 symbols with the offset (rad)", final, 1e-4)], curve


def _jitter_theory(lk, bn_t, ebn0_db, zeta=ZETA):
    """var(theta) from noise: var(e) sum h^2, var(e) = sigma_z^2 / 2 at unit symbols."""
    s2z = float(lk._sigma2(ebn0_db)) * lk.clean()["noise_gain"]
    b, a = _ez(bn_t, zeta)
    imp = np.zeros(20000)
    imp[0] = 1.0
    h = imp - lfilter(b, a, imp)  # theta / phi = 1 - E
    return s2z / 2.0 * float(np.sum(h ** 2))


def p4():
    lk = link()
    bn = 10e3
    ebn0 = 15.0 - 10 * np.log10(2)  # Es/N0 15 dB
    rx = LoopReceiver(lk, carrier=Loop(bn))
    th0 = float(np.angle(rx.ref["gain"]))
    vs = []
    for s in range(8):
        r = rx.run(ebn0, 300 + s)
        sel = rx.counted()
        sel[:400] = False
        vs.append(np.mean((r.theta[sel] - th0) ** 2))
    v = float(np.mean(vs))
    th = _jitter_theory(lk, bn / RS, ebn0)
    return check("P4 carrier loop phase jitter from noise vs linear theory, Es/N0 15 dB "
                 "(relative)", abs(v / th - 1), 0.10, sim=v, theory=th)


def _crossing(rx, pts, target=1e-3, seed=7):
    res = rx.monte_carlo(pts, min_errors=400, max_bits=4e6, seed=seed)
    return res.at_ber(target), res


def _theory_crossing(fn, target=1e-3):
    e = np.linspace(0, 20, 4001)
    b = fn(e)
    k = np.argmax(b < target)
    return float(np.interp(np.log10(target), np.log10(b[[k, k - 1]]), e[[k, k - 1]]))


def p5():
    lk = link()
    rx = LoopReceiver(lk, carrier=Loop(10e3), timing=Loop(5e3), cfo_hz=2e3, sco_ppm=50,
                      settle=500)
    x, res = _crossing(rx, [5.5, 6.5, 7.5])
    th = _theory_crossing(lambda e: ber_theory(e, "qpsk"))
    return check("P5 Gardner + carrier loops, 2 kHz and 50 ppm offsets: Eb/N0 penalty at BER "
                 "1e-3 (dB)", x - th, 0.2, ber=res.ber.tolist(), ebn0=res.ebn0_db.tolist(),
                 slips=res.extra["slips"].tolist(), blocks=res.extra["blocks"].tolist()), res


def p6():
    lk = link()
    pn = PhaseNoise([(f, l + 17.0) for f, l in MASK])
    bn = 10e3
    rx = LoopReceiver(lk, carrier=Loop(bn), phase_noise=pn)
    v_pn = rx.residual_phase_var()

    def pred(e):
        e = np.atleast_1d(e)
        return np.array([ber_gaussian_phase(x, np.sqrt(v_pn + _jitter_theory(lk, bn / RS, x)))[0]
                         for x in e])

    th = _theory_crossing(pred)
    x, res = _crossing(rx, [th - 0.6, th, th + 0.6])
    return check("P6 phase noise (mask + 17 dB) through the carrier loop: Monte Carlo vs "
                 "Gaussian phase error prediction at BER 1e-3 (dB)", abs(x - th), 0.3,
                 residual_rms_deg=float(np.degrees(np.sqrt(v_pn))), sim=x, predicted=th,
                 slips=res.extra["slips"].tolist(), blocks=res.extra["blocks"].tolist()), res


def plot_all(out, c1, c3, r5, r6):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 3, figsize=(15, 4.2))
    ax[0].semilogx(c1["f"], 10 * np.log10(c1["welch"]), lw=0.8, label="generated (Welch)")
    ax[0].semilogx(c1["f"], 10 * np.log10(c1["mask"]), "k--", lw=1, label="mask L(f)")
    ax[0].set(xlabel="offset (Hz)", ylabel="dBc/Hz", title="P1 phase noise synthesis")
    ax[0].legend()
    ax[1].plot(c3["k"], c3["sim"], lw=1, label="loop")
    ax[1].plot(c3["k"], c3["lin"], "k--", lw=1, label="linear E(z)")
    ax[1].set(xlabel="symbol", ylabel="phase error (rad)", title="P3 1 kHz carrier offset")
    ax[1].legend()
    e = np.linspace(4, 10, 61)
    ax[2].semilogy(e, ber_theory(e, "qpsk"), "k--", lw=1, label="QPSK theory")
    ax[2].semilogy(r5.ebn0_db, r5.ber, "o-", label="P5 both loops, offsets")
    ax[2].semilogy(r6.ebn0_db, r6.ber, "s-", label="P6 phase noise + loop")
    ax[2].set(xlabel="Eb/N0 (dB)", ylabel="BER", title="BER with tracking loops")
    ax[2].legend()
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id",
                    default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6e2-sync")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    r1, c1 = p1()
    r3, c3 = p3()
    r5, res5 = p5()
    r6, res6 = p6()
    results = [*r1, p2(), *r3, p4(), r5, r6]
    plot_all(out, c1, c3, res5, res6)
    ok = all(r["pass"] for r in results)
    resj = {"commit": commit(), "checks": results, "pass": ok}
    (out / "result.json").write_text(json.dumps(resj, indent=1))
    write_note(out, a.run_id, resj)
    return 0 if ok else 1


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:g}"
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        rows.append(f"| {c['check']} | {c['worst']:.3g} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M6-rf", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: do phase noise and the tracking loops match their closed forms?", "",
        "> Generated by `validation/m6e2_sync_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does the phase noise generator reproduce a mask, do the carrier and "
         "timing loops behave as their linear models say, and does BER with loops and phase "
         "noise match the closed-form predictions?"),
        ("- **Setup:** checks P1 to P6 in `validation/m6e2_sync_checks.py` (QPSK, 1 Msym/s, "
         "synthetic phase noise mask, ideal channel)."),
        ("- **Reference:** closed forms: the mask integral, the linear loop's error transfer "
         "E(z), coherent QPSK BER, and QPSK BER averaged over a Gaussian phase error."),
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass: LO phase noise from a mask, Gardner timing and "
         "decision-directed carrier loops may feed BER conclusions. Not covered: acquisition "
         "(the receiver starts locked from a preamble), resolving cycle slips (counted and "
         "reported, not undone), false lock, and phase "
         "noise faster than the symbol rate (it is applied, but its intercarrier effect is not "
         "gated)."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
