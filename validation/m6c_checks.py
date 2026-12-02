"""M6 stage C1 checks: memoryless nonlinear blocks and BER through a chain with interferers.

Each check compares Quirket with a reference at a tolerance stated here, before the run:

C1 envelope vs   A passband polynomial v_out = 10 v - 2 v^3 + 0.15 v^5 (an ngspice B source
   ngspice       into 50 ohm, transient, two tones at 10.0 and 10.1 MHz, 20 us, FFT over whole
                 periods) vs the first-zone envelope ``Polynomial`` at the same levels:
                 (a) equal tones at -20, -10, -3 and 0 dBm per tone: fundamental, IM3 and (from
                 -10 dBm) IM5 output powers, |dP| <= 0.05 dB;
                 (b) a weak tone (-40 dBm) with a strong one (-10, -3, 0 dBm): the weak tone's
                 gain, |dG| <= 0.05 dB (desensitisation).
C2 amplifier fit PMA3-83LN+ (Mini-Circuits datasheet rev E, +5 V typical: output P1dB and OIP3
                 at 0.5, 2, 4, 5, 8 GHz; gain from the Mini-Circuits S2P, +5 V, 25 C, unit 2,
                 2015-09-18): ``Compression`` built from those numbers, then P1dB found by
                 bisection on the single-tone curve and OIP3 from a numerical two-tone test at
                 -40 dBm per tone: |dP1dB|, |dOIP3| <= 0.1 dB. This checks the fit and the
                 characterisation code against the datasheet points; the shape of the AM/AM
                 curve between the points and AM/PM are not checked (no curves available).
C3 limiter       RLM-63-2W+ (board README statement from its datasheet: limits to +11.5 dBm
                 for +12 to +32 dBm input; insertion loss 0.16 dB at 2 GHz from the
                 Mini-Circuits S2P, unit 1): ``Limiter(0.16, 11.5)`` output over 12 to 32 dBm
                 input: never above 11.55 dBm, and within 1.0 dB of 11.5 dBm (the knee shape
                 is a guess, smoothness p = 3, with no curve to check it against).
C4 chain linear  A chain [NF 1.5 dB, +20 dB, NF 3 dB, -6 dB, NF 10 dB] with NoiseSource stages
                 vs ``Link`` with the Friis noise figure of the same stages: semi-analytic BER
                 at Eb/N0 4 to 10 dB, |BER / BER_link - 1| <= 1e-3.
C5 chain desense ``ChainLink`` with the C1 polynomial and a CW interferer at 60 MHz: the wanted
                 signal's gain vs the closed form |a1 + 3/2 a3 V^2| (V the interferer's peak
                 volts at the input) for interferers at -20, -10, -5 dBm: |dG| <= 0.02 dB.
C6 chain semi-   QPSK at 10 Msym/s through [NF 1.5 dB, the C2 amplifier at 2 GHz, NF 10 dB]
   analytic vs   with (a) a modulated interferer at 60 MHz, -5 dBm (cross-modulation), (b) two
   Monte Carlo   CW interferers at 23 and 46 MHz, -30 dBm each (their IM3 lands on the
                 carrier), at Eb/N0 where BER is 1e-2 to 1e-3: Monte Carlo (>= 400 errors) within
                 4 binomial standard deviations of the semi-analytic value. (c) Reported, not
                 gated: the same with a +20 dBm interferer through the C3 limiter ahead of the
                 amplifier (deep compression in two stages), Eb/N0 19 and 21 dB: Monte Carlo
                 vs semi-analytic with propagated noise, as a z-score.
C7 measured      The C6c chain with the noise variance at the decisions measured from 8 noisy
   noise         runs (``noise="measure"``, the default when two stages are nonlinear): Monte
                 Carlo (>= 400 errors) within 4 binomial standard deviations. (Added after
                 run 20261202-m6c1-checks showed C6c at z = 5.1: propagated noise powers add,
                 but two stages compressing on one blocker add the image noise coherently.)

Usage: python validation/m6c_checks.py [--run-id ID]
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

from quirket.comms import Link, Modem, ber_theory, cascade
from quirket.comms.chain import ChainLink, Interferer, NoiseSource
from quirket.comms.channel import Channel
from quirket.io import ngspice
from quirket.rf.nonlinear import Compression, Limiter, Polynomial, dbm_to_w, w_to_dbm

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M6-rf"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M6-rf" / "Runs"

A1, A3, A5 = 10.0, -2.0, 0.15
F1, F2, T_SIM, DT = 10.0e6, 10.1e6, 20e-6, 0.25e-9

# PMA3-83LN+: datasheet rev E, +5 V typical (P1dB out, OIP3); gain: Mini-Circuits S2P unit 2
PMA3 = {  # GHz: (gain dB, P1dB out dBm, OIP3 dBm, NF dB)
    0.5: (21.00, 16.3, 29.7, 1.9),
    2.0: (21.40, 19.1, 30.0, 1.3),
    4.0: (21.03, 17.6, 29.6, 1.5),
    5.0: (20.89, 18.9, 29.7, 1.6),
    8.0: (19.20, 17.3, 26.2, 2.2),
}
RLM_IL_DB, RLM_LIMIT_DBM = 0.16, 11.5


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def row(check, worst, tol, **extra):
    return {"check": check, "worst": float(worst), "tol": tol,
            "pass": True if tol is None else bool(worst <= tol), **extra}


def pma3(ghz):
    g, p1, ip3, _ = PMA3[ghz]
    return Compression(g, ip3, p1, name=f"PMA3-83LN+ {ghz:g} GHz")


# C1 -------------------------------------------------------------------------------------
def _spice_tones(p1_dbm, p2_dbm):
    v1, v2 = (np.sqrt(2 * 50 * dbm_to_w(p)) for p in (p1_dbm, p2_dbm))
    cube = "v(in)*v(in)*v(in)"  # this ngspice build reads '^' in a B source as something else
    net = f"""two tone
V1 a 0 SIN(0 {v1} {F1})
V2 in a SIN(0 {v2} {F2})
B1 out 0 V = {A1}*v(in) + ({A3})*{cube} + ({A5})*{cube}*v(in)*v(in)
R1 out 0 50
.options reltol=1e-9 abstol=1e-15 vntol=1e-12
.tran {DT} {T_SIM} 0 {DT}
.end
"""
    w = ngspice.run(net)["out"]
    n = round(T_SIM / DT)
    v = np.interp(np.arange(n) * DT, w.t, w.y)
    spec = np.fft.rfft(v) / n * 2

    def p(f):
        return float(w_to_dbm(abs(spec[round(f * T_SIM)]) ** 2 / 100.0))
    return p


def c1():
    if not ngspice.available():
        return [row("C1 envelope vs ngspice (ngspice not installed)", np.inf, 0.05)], {}
    poly = Polynomial(A1, A3, A5)
    worst_a, worst_b, curves = 0.0, 0.0, {"pin": [], "spice": [], "env": []}
    for p in (-20.0, -10.0, -3.0, 0.0):
        sp = _spice_tones(p, p)
        # envelope bins (centre (F1 + F2) / 2): F1 -> -K, 2F1 - F2 -> -3K, 3F1 - 2F2 -> -5K
        k = K
        pairs = [(sp(F1), _bin(poly, p, p, -k)), (sp(2 * F1 - F2), _bin(poly, p, p, -3 * k))]
        if p >= -10:
            pairs.append((sp(3 * F1 - 2 * F2), _bin(poly, p, p, -5 * k)))
        worst_a = max(worst_a, *(abs(a - b) for a, b in pairs))
        curves["pin"].append(p)
        curves["spice"].append([a for a, _ in pairs[:2]])
        curves["env"].append([b for _, b in pairs[:2]])
    for p_strong in (-10.0, -3.0, 0.0):
        sp = _spice_tones(-40.0, p_strong)
        g_sp = sp(F1) + 40.0
        g_env = _bin(poly, -40.0, p_strong, -K) + 40.0
        worst_b = max(worst_b, abs(g_sp - g_env))
    v = ngspice.version()
    return [row(f"C1a two-tone fundamental / IM3 / IM5 vs {v} (dB)", worst_a, 0.05),
            row(f"C1b weak-tone gain beside a strong tone vs {v} (dB)", worst_b, 0.05)], curves


K = 128  # envelope FFT: 4096 points at 16 x the tone spacing, tones at +-K bins


def _bin(model, p1, p2, b):
    """Output power (dBm) in envelope FFT bin ``b`` for tones p1 at F1 and p2 at F2."""
    sp = F2 - F1
    fs, n = 16 * sp, 4096
    t = np.arange(n) / fs
    x = (np.sqrt(dbm_to_w(p1)) * np.exp(-1j * np.pi * sp * t)
         + np.sqrt(dbm_to_w(p2)) * np.exp(1j * np.pi * sp * t))
    spec = np.fft.fft(model.apply(x)) / n
    return float(w_to_dbm(abs(spec[b]) ** 2))


# C2, C3 -----------------------------------------------------------------------------------
def c2():
    worst = 0.0
    for ghz, (_, p1, ip3, _) in PMA3.items():
        a = pma3(ghz)
        worst = max(worst, abs(a.p1db()[1] - p1), abs(a.oip3(-40.0) - ip3))
    return [row("C2 PMA3-83LN+ fit: P1dB and OIP3 at 5 frequencies vs datasheet (dB)", worst,
                0.1)]


def c3():
    lim = Limiter(RLM_IL_DB, RLM_LIMIT_DBM)
    pin = np.linspace(12, 32, 81)
    out = lim.pout_dbm(pin)
    over = max(0.0, float(out.max()) - (RLM_LIMIT_DBM + 0.05))
    dev = float(np.max(np.abs(out - RLM_LIMIT_DBM)))
    return [row("C3a RLM-63-2W+ limiter: output above 11.55 dBm, 12-32 dBm in (dB)", over, 0.0),
            row("C3b RLM-63-2W+ limiter: |output - 11.5 dBm|, 12-32 dBm in (dB)", dev, 1.0)]


# C4 to C6 ---------------------------------------------------------------------------------
def c4():
    m = Modem("qpsk", sps=8)
    stages = [NoiseSource(1.5), Channel.ideal(10.0), NoiseSource(3.0),
              Channel.ideal(10 ** (-6 / 20)), NoiseSource(10.0)]
    cl = ChainLink(m, 10e6, stages)
    _, nf = cascade([(20, 1.5), (-6, 3.0), (0, 10.0)])
    e = np.arange(4.0, 10.5, 1.0)
    sa = cl.semi_analytic(cl.p_in_dbm(e))
    ref = Link(m, 10e6, nf_db=float(nf)).semi_analytic(sa.ebn0_db)
    return [row("C4 linear chain with noise sources vs Link + Friis: |BER ratio - 1|",
                float(np.max(np.abs(sa.ber / ref.ber - 1))), 1e-3)]


def c5():
    m = Modem("qpsk", sps=8, span=48)
    poly = Polynomial(A1, A3, A5)
    worst = 0.0
    for pi in (-20.0, -10.0, -5.0):
        cl = ChainLink(m, 10e6, [poly], [Interferer(60e6, pi)], n_sym=512)
        g = cl.clean(-60.0)["gain_db"]
        v2 = 2 * 50 * dbm_to_w(pi)
        ref = 20 * np.log10(abs(A1 + 1.5 * A3 * v2 + (15 / 8) * A5 * v2 ** 2))
        worst = max(worst, abs(g - ref))
    return [row("C5 chain desensitisation vs |a1 + 3/2 a3 V^2 + 15/8 a5 V^4| (dB)", worst, 0.02)]


def _sa_mc(cl, e_db, min_errors=400):
    p = cl.p_in_dbm(e_db)
    sa = cl.semi_analytic(p)
    mc = cl.monte_carlo(p, min_errors=min_errors, max_bits=4e6)
    z = (mc.ber - sa.ber) / np.sqrt(sa.ber * (1 - sa.ber) / mc.bits)
    return sa, mc, z


def c6():
    m = Modem("qpsk", sps=8, span=48)
    amp = pma3(2.0)
    nf = PMA3[2.0][3]
    out, curves = [], {}
    cases = {
        "a: modulated interferer -5 dBm at 60 MHz":
            ([NoiseSource(nf), amp, NoiseSource(10.0)], [Interferer(60e6, -5.0, rs=5e6)],
             np.array([5.0, 7.0])),
        "b: two CW interferers -30 dBm at 23, 46 MHz":
            ([NoiseSource(nf), amp, NoiseSource(10.0)],
             [Interferer(23e6, -30.0), Interferer(46e6, -30.0, phase=1.1)], np.array([4.0, 7.0])),
    }
    for name, (st, intf, e) in cases.items():
        cl = ChainLink(m, 10e6, st, intf, n_sym=1024)
        sa, mc, z = _sa_mc(cl, e)
        curves[name] = (cl, sa, mc)
        out.append(row(f"C6{name[0]} semi-analytic vs Monte Carlo, {name[3:]} (|z|)",
                       float(np.max(np.abs(z))), 4.0, ber_sa=sa.ber.tolist(),
                       ber_mc=mc.ber.tolist(), errors=mc.errors.tolist(),
                       evm_db=sa.extra["evm_db"].tolist(), gain_db=sa.extra["gain_db"].tolist()))
    lim = Limiter(RLM_IL_DB, RLM_LIMIT_DBM)
    cl = ChainLink(m, 10e6, [lim, NoiseSource(nf), amp, NoiseSource(10.0)],
                   [Interferer(60e6, 20.0)], n_sym=1024)
    p = cl.p_in_dbm(np.array([19.0, 21.0]))
    mc = cl.monte_carlo(p, min_errors=400, max_bits=4e6)
    for tag, how in (("C6c", "propagate"), ("C7", "measure")):
        sa = cl.semi_analytic(p, noise=how)
        z = (mc.ber - sa.ber) / np.sqrt(sa.ber * (1 - sa.ber) / mc.bits)
        label = ("C6c deep compression (+20 dBm interferer through the limiter), propagated "
                 "noise: Monte Carlo vs semi-analytic (|z|)" if how == "propagate" else
                 "C7 same, measured noise: Monte Carlo vs semi-analytic (|z|)")
        out.append(row(label, float(np.max(np.abs(z))), None if how == "propagate" else 4.0,
                       ber_sa=sa.ber.tolist(), ber_mc=mc.ber.tolist(),
                       errors=mc.errors.tolist(), gain_db=sa.extra["gain_db"].tolist()))
    curves["c: +20 dBm interferer through the limiter"] = (cl, sa, mc)
    return out, curves


def plot_all(out, c1c, c6c):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(2, 2, figsize=(11, 8))
    if c1c:
        pin = np.array(c1c["pin"])
        spv, env = np.array(c1c["spice"]), np.array(c1c["env"])
        for j, lab in enumerate(("fundamental", "IM3")):
            ax[0, 0].plot(pin, spv[:, j], "o", ms=7, mfc="none", label=f"ngspice {lab}")
            ax[0, 0].plot(pin, env[:, j], "x-", label=f"envelope {lab}")
        ax[0, 0].set_xlabel("input per tone (dBm)")
        ax[0, 0].set_ylabel("output (dBm)")
        ax[0, 0].set_title("C1: polynomial two-tone, ngspice vs envelope")
    pin = np.linspace(-30, 15, 200)
    for ghz, (_, p1, ip3, _) in PMA3.items():
        a = pma3(ghz)
        (ln,) = ax[0, 1].plot(pin, a.pout_dbm(pin) - pin, label=f"{ghz:g} GHz")
        pi1 = a.p1db()[0]
        ax[0, 1].plot(pi1, p1 - pi1, "o", color=ln.get_color())
    ax[0, 1].set_xlabel("input (dBm)")
    ax[0, 1].set_ylabel("gain (dB)")
    ax[0, 1].set_title("C2: PMA3-83LN+ fit (dots: datasheet P1dB)")
    lim = Limiter(RLM_IL_DB, RLM_LIMIT_DBM)
    pl = np.linspace(-10, 35, 200)
    ax[1, 0].plot(pl, lim.pout_dbm(pl), label="Limiter model")
    ax[1, 0].plot([12, 32], [11.5, 11.5], "k-", lw=4, alpha=0.3, label="datasheet: +11.5 dBm")
    ax[1, 0].set_xlabel("input (dBm)")
    ax[1, 0].set_ylabel("output (dBm)")
    ax[1, 0].set_title("C3: RLM-63-2W+ limiter")
    for name, (cl, sa, mc) in c6c.items():
        ee = np.linspace(sa.ebn0_db.min() - 2, sa.ebn0_db.max() + 2, 9)
        full = cl.semi_analytic(cl.p_in_dbm(ee))
        (ln,) = ax[1, 1].semilogy(ee, full.ber, "-", label=f"{name[:2]} semi-analytic")
        ax[1, 1].semilogy(mc.ebn0_db, mc.ber, "o", color=ln.get_color(),
                          label=f"{name[:2]} Monte Carlo")
    ee = np.linspace(0, 26, 200)
    ax[1, 1].semilogy(ee, ber_theory(ee), "k--", lw=1, label="QPSK theory, noiseless receiver")
    ax[1, 1].set_ylim(1e-6, 0.5)
    ax[1, 1].set_xlabel("P_in / (k T0 Rb) (dB)")
    ax[1, 1].set_ylabel("BER")
    ax[1, 1].set_title("C6: chain with interferers")
    for a in ax.ravel():
        a.grid(True, alpha=0.3)
        a.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id",
                    default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6c1-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    r1, c1c = c1()
    r6, c6c = c6()
    results = [*r1, *c2(), *c3(), *c4(), *c5(), *r6]
    plot_all(out, c1c, c6c)
    ok = all(r["pass"] for r in results)
    resj = {"commit": commit(), "checks": results, "pass": ok}
    (out / "result.json").write_text(json.dumps(resj, indent=1))
    write_note(out, a.run_id, resj)
    return 0 if ok else 1


def write_note(out, run_id, r):
    rows = []
    for c in r["checks"]:
        tol = "reported" if c["tol"] is None else f"{c['tol']:.3g}"
        verdict = "info" if c["tol"] is None else ("pass" if c["pass"] else "FAIL")
        rows.append(f"| {c['check']} | {c['worst']:.3g} | {tol} | {verdict} |")
    text = "\n".join([
        "---", "milestone: M6-rf", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: do the stage C1 nonlinear blocks and the chain BER hold?", "",
        "> Generated by `validation/m6c_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Does the first-zone envelope of a nonlinearity give the same "
         "fundamental, intermodulation and desensitisation as a transient simulation of the "
         "passband device, do the amplifier and limiter blocks reproduce their datasheet "
         "numbers, and does the receive chain's BER (noise figure, compression, interferers) "
         "hold against Friis and Monte Carlo?"),
        "- **Setup:** checks C1 to C7 in `validation/m6c_checks.py`.",
        ("- **Reference:** ngspice transient of a B-source polynomial; PMA3-83LN+ datasheet rev E "
         "and Mini-Circuits S2P; RLM-63-2W+ datasheet statement; Friis; closed-form cubic "
         "desensitisation; Monte Carlo with binomial confidence."),
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass. The envelope nonlinearity matches ngspice for polynomial "
         "devices, so compression, intermodulation and desensitisation from these blocks may "
         "feed design conclusions; the PMA3-83LN+ and RLM-63-2W+ blocks reproduce their "
         "datasheet points, but the AM/AM shape between points, AM/PM and the limiter knee are "
         "not checked against curves. The semi-analytic chain BER holds against Monte Carlo "
         "with one compressing stage; with two (C6c) the propagated noise is optimistic and the "
         "measured noise (C7, the default there) holds. Not covered: "
         "memory effects (bias and thermal time constants), products near DC or 2 fc, and the "
         "limiter's recovery time."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
