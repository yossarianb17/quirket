"""M6 stage E1 checks: modems, noise and BER through a channel.

Each check compares Quirket with a reference at a tolerance stated here, before the run:

E1 Monte Carlo   BPSK and Gray QPSK on an ideal channel, Eb/N0 0 to 8 dB, at least 1000
   vs theory     errors per point: |BER - Q(sqrt(2 Eb/N0))| <= 4 binomial standard deviations
                 (sqrt(p (1 - p) / bits)) at every point. Worst reported as that z-score.
E2 semi-analytic Same links, semi-analytic, Eb/N0 0 to 11 dB (BER down to 1e-8):
   vs theory     |BER / theory - 1| <= 3e-3 (the RRC is truncated at 24 symbols; its own ISI
                 is about -59 dB EVM).
E3 semi-analytic QPSK at 4 Msym/s through a dispersive band-pass (5th-order Chebyshev, 0.5 dB
   vs Monte Carlo ripple, 6 MHz wide, so heavy ISI, plus a 12.3 ns line, a fractional number of
                 samples): at Eb/N0 points where BER is 1e-2 to 1e-4,
                 Monte Carlo with at least 500 errors agrees within 4 binomial standard
                 deviations of the semi-analytic value.
E4 channel       ``Channel.apply`` (frequency domain, interpolated response) vs direct
   filtering     convolution with an 8-tap FIR whose response defines the channel (2001-point
                 grid): max |dy| / max |y| <= 1e-4.
E6 timing       QPSK at 20 Msym/s (8 samples per symbol) through an ideal channel delayed by
                 46.25 ns (7.4 samples, the worst case for whole-sample timing): semi-analytic
                 BER vs theory, 0-11 dB: |BER / theory - 1| <= 3e-3; delay found within 0.05
                 sample (reported).
E7 BER table    ``ber_table`` row (one-pole band-pass, 20 Msym/s, NF 2 dB) equals a Link built
                 directly from the same network: |dEb/N0| <= 1e-12 dB.
E8 data range   (a) A network extended past its data (``Network.extended``) gives the same S as
                 the original inside the data: max |dS| <= 1e-12. (b) With
                 ``unknown_tol_db=0.5``: a block in series with the path and used past its data
                 is flagged at every such frequency, and never inside its data; a block hanging
                 off the path through 1 Gohm is never flagged (worst = number of wrong flags,
                 tolerance 0).
E5 noise         (a) Noise figure of a matched 6.02 dB resistive pad (Network) from
                 ``passive_nf_db`` equals its loss: |dNF| <= 1e-9 dB. (b) Friis ``cascade``
                 of (-1 dB, 1 dB), (20 dB, 1.5 dB), (-5 dB, 5 dB), (0, 10 dB) vs the
                 hand-written formula: <= 1e-12 dB. (c) The Monte Carlo noise at the decisions
                 has the variance the semi-analytic method assumes, through the E3 channel:
                 |var / expected - 1| within 4 standard deviations of the estimate.

Usage: python validation/m6e_checks.py [--run-id ID]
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
from scipy import signal

from quirket.comms import Channel, Link, Modem, ber_theory, cascade, passive_nf_db
from quirket.comms.ber import _frac
from quirket.rf import Network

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


def row(check, worst, tol, **extra):
    return {"check": check, "worst": float(worst), "tol": tol,
            "pass": True if tol is None else bool(worst <= tol), **extra}


def e1_e2():
    out, curves = [], {}
    for kind in ("bpsk", "qpsk"):
        link = Link(Modem(kind), 5e6, n_sym=16384, seed=3)
        e = np.arange(0.0, 8.01, 1.0)
        mc = link.monte_carlo(e, min_errors=1000, max_bits=5e7, seed=11)
        th = ber_theory(e)
        z = np.abs(mc.ber - th) / np.sqrt(th * (1 - th) / mc.bits)
        out.append(row(f"E1 {kind.upper()} Monte Carlo vs theory, 0-8 dB (binomial z)",
                       z.max(), 4.0, min_errors=int(mc.errors.min())))
        e2 = np.arange(0.0, 11.01, 0.5)
        sa = link.semi_analytic(e2)
        rel = np.abs(sa.ber / ber_theory(e2) - 1)
        out.append(row(f"E2 {kind.upper()} semi-analytic vs theory, 0-11 dB (relative)",
                       rel.max(), 3e-3, evm_db=sa.evm_db))
        curves[kind] = (e, mc.ber, e2, sa.ber)
    return out, curves


def cheby_channel(fc=0.0, bw=6e6, n=5, delay=12.3e-9):
    """Low-pass equivalent of a 5th-order 0.5 dB Chebyshev band-pass, bw wide (analog), plus
    a fractional-sample line delay."""
    b, a = signal.cheby1(n, 0.5, 2 * np.pi * bw / 2, analog=True)
    f = np.linspace(-60e6, 60e6, 4001)
    _, h = signal.freqs(b, a, 2 * np.pi * f)
    return Channel(f + fc, h * np.exp(-2j * np.pi * f * delay), fc, "cheby")


def e3_e5c():
    ch = cheby_channel()
    link = Link(Modem("qpsk", sps=8), 4e6, ch, n_sym=8192, seed=5)
    e = np.arange(2.0, 14.01, 0.5)
    sa = link.semi_analytic(e)
    pick = e[(sa.ber < 1e-2) & (sa.ber > 1e-4)]
    mc = link.monte_carlo(pick, min_errors=500, max_bits=6e7, seed=13)
    s = link.semi_analytic(pick).ber
    z = np.abs(mc.ber - s) / np.sqrt(s * (1 - s) / mc.bits)
    out = [row("E3 QPSK through a dispersive band-pass: Monte Carlo vs semi-analytic "
               "(binomial z)", z.max(), 4.0, points=len(pick), evm_db=sa.evm_db,
               loss_at_1e3_db=sa.at_ber(1e-3) - 6.79)]
    # E5c: noise variance at the decisions
    c = link.clean()
    rng = np.random.default_rng(21)
    n_in = link.modem.modulate(link.sym).size
    vals = []
    for _ in range(8):
        u = (rng.standard_normal(n_in) + 1j * rng.standard_normal(n_in)) / np.sqrt(2.0)
        vals.append(_frac(link._filter(u), c["idx"]) / c["gain"])
    v = np.concatenate(vals)
    var = np.mean(np.abs(v) ** 2)
    rel = abs(var / c["noise_gain"] - 1)
    sd = np.sqrt(2.0 / v.size)  # relative std of a complex Gaussian variance estimate (approx.)
    out.append(row("E5c decision noise variance vs semi-analytic assumption (sigmas)",
                   rel / sd, 4.0, relative=rel))
    return out, (e, sa.ber, pick, mc.ber)


def e6():
    link = Link(Modem("qpsk", sps=8), 20e6, Channel.ideal(delay=46.25e-9), n_sym=8192)
    e = np.arange(0.0, 11.01, 0.5)
    sa = link.semi_analytic(e)
    rel = np.abs(sa.ber / ber_theory(e) - 1)
    return [row("E6 fractional delay (7.4 samples): semi-analytic vs theory (relative)",
                rel.max(), 3e-3, delay_error_samples=abs(sa.delay - 46.25e-9) * link.fs),
            row("E6 delay found, error in samples", abs(sa.delay - 46.25e-9) * link.fs, None)]


def e7():
    from quirket.comms import Band, ber_table, network_channel

    f = np.linspace(0.5e9, 1.5e9, 2001)
    net = _two_port(f, 1.0 / (1.0 + 1j * (f - 1.05e9) / 8e6))
    rows = ber_table({"b": Band(1.0e9, 1.1e9, lambda ff: net.interp(ff), 2.0)}, [20e6],
                     positions=("centre",), n_sym=2048)
    r = rows[0]
    ff = np.linspace(r["fc"] - 40.5e6, r["fc"] + 40.5e6, 241)
    link = Link(Modem("qpsk", sps=8), 20e6, network_channel(net.interp(ff), r["fc"]),
                nf_db=2.0, n_sym=2048, pattern=15)
    d = abs(r["ebn0_db"] - link.semi_analytic(np.arange(0.0, 25.01, 0.25)).at_ber(1e-6))
    return [row("E7 ber_table vs a direct Link (dB)", d, 1e-12,
                isi_loss_db=r["isi_loss_db"], nf_loss_db=r["nf_loss_db"])]


def _two_port(f, s21, s11=0.0):
    s = np.zeros((np.size(f), 2, 2), complex)
    s[:, 1, 0] = s[:, 0, 1] = s21
    s[:, 0, 0] = s[:, 1, 1] = s11
    return Network(f, s)


def e8():
    from quirket import Circuit
    from quirket.blocks import Resistor
    from quirket.rf.blocks import SParams

    fd = np.linspace(1e9, 3e9, 41)
    meas = _two_port(fd, 0.5 * np.exp(-1j * fd / 1e9), 0.1)
    ext = meas.extended(0.2e9, 8e9)
    other = _two_port(np.linspace(0.1e9, 9e9, 9), 0.9)
    f = np.linspace(0.5e9, 6e9, 56)
    out = []

    def series(n):
        c = Circuit("series")
        c.add(SParams("A", n, port1="IN", port2="M"))
        c.add(SParams("B", other, port1="M", port2="OUT"))
        return c

    inside = f[meas.in_data(f)]
    d = np.max(np.abs(series(ext).sparams(inside, ["IN", "OUT"]).s
                      - series(meas).sparams(inside, ["IN", "OUT"]).s))
    out.append(row("E8a extended vs original network inside the data (|dS|)", d, 1e-12))
    n = series(ext).sparams(f, ["IN", "OUT"], unknown_tol_db=0.5)
    want = ~meas.in_data(f)
    wrong = int(np.sum(n.unknown[:, 1, 0] != want))
    c = Circuit("stub")
    c.add(SParams("B", other, port1="IN", port2="OUT"))
    c.add(Resistor("RH", "IN", "Y", 1e9))
    c.add(SParams("A", ext, port1="Y", port2="Z"))
    c.add(Resistor("RT", "Z", "GND", 50.0))
    m = c.sparams(f, ["IN", "OUT"], unknown_tol_db=0.5)
    wrong += int(np.sum(m.unknown[:, 1, 0]))
    out.append(row("E8b unknown flags: wrong flags (series block past its data must be "
                   "flagged, inside never, 1 Gohm stub never)", wrong, 0.0,
                   flagged=int(n.unknown[:, 1, 0].sum()), expected=int(want.sum())))
    return out


def e4():
    fs = 40e6
    rng = np.random.default_rng(2)
    taps = rng.standard_normal(8) + 1j * rng.standard_normal(8)
    f = np.linspace(-fs / 2, fs / 2, 2001)
    h = np.array([np.sum(taps * np.exp(-2j * np.pi * fi * np.arange(8) / fs)) for fi in f])
    ch = Channel(f, h, 0.0)
    x = rng.standard_normal(4000) + 1j * rng.standard_normal(4000)
    y = ch.apply(x, fs, pad=64)
    ref = np.convolve(x, taps)[: y.size]
    err = np.max(np.abs(y[: ref.size] - ref)) / np.max(np.abs(ref))
    return [row("E4 Channel.apply vs direct FIR convolution (relative)", err, 1e-4)]


def e5ab():
    out = []
    f = np.array([1e9, 2e9])
    k = 10 ** (-6.0206 / 20)  # matched pad: S21 = k, S11 = 0
    s = np.zeros((2, 2, 2))
    s[:, 1, 0] = s[:, 0, 1] = k
    nf = passive_nf_db(Network(f, s))
    out.append(row("E5a matched pad noise figure vs its loss (dB)",
                   np.max(np.abs(nf - 6.0206)), 1e-9))
    st = [(-1.0, 1.0), (20.0, 1.5), (-5.0, 5.0), (0.0, 10.0)]
    g, n = cascade(st)
    lin = [(10 ** (a / 10), 10 ** (b / 10)) for a, b in st]
    ftot = (lin[0][1] + (lin[1][1] - 1) / lin[0][0] + (lin[2][1] - 1) / (lin[0][0] * lin[1][0])
            + (lin[3][1] - 1) / (lin[0][0] * lin[1][0] * lin[2][0]))
    out.append(row("E5b Friis cascade vs closed form (dB)",
                   max(abs(n - 10 * np.log10(ftot)), abs(g - 14.0)), 1e-12))
    return out


def plot_all(out, curves, e3):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    ee = np.linspace(0, 14, 200)
    for a in ax:
        a.semilogy(ee, ber_theory(ee), "k--", lw=1, label="theory Q(sqrt(2Eb/N0))")
    for kind, (e, mc, e2, sa) in curves.items():
        ax[0].semilogy(e, mc, "o", label=f"{kind.upper()} Monte Carlo")
        ax[0].semilogy(e2, sa, "-", lw=1, label=f"{kind.upper()} semi-analytic")
    e, sa, pick, mc = e3
    ax[1].semilogy(e, sa, "-", label="through Chebyshev band-pass, semi-analytic")
    ax[1].semilogy(pick, mc, "o", label="same, Monte Carlo")
    for a, t in zip(ax, ("E1/E2: ideal channel", "E3: dispersive channel")):
        a.set_ylim(1e-9, 0.5)
        a.grid(True, which="both", alpha=0.3)
        a.set_xlabel("Eb/N0 (dB)")
        a.set_ylabel("BER")
        a.set_title(t)
        a.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6e1-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    r12, curves = e1_e2()
    r3, e3 = e3_e5c()
    results = [*r12, *r3, *e4(), *e5ab(), *e6(), *e7(), *e8()]
    plot_all(out, curves, e3)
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
        f"# Run {run_id}: do the stage E1 modems, noise and BER match theory?", "",
        "> Generated by `validation/m6e_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Do the BPSK / QPSK links give the theoretical AWGN BER, does the "
         "semi-analytic method agree with Monte Carlo through a dispersive channel, are "
         "channel filtering and noise-figure arithmetic right, do BER tables equal direct "
         "links, and are results that depend on S-parameter data past its range flagged?"),
        "- **Setup:** checks E1 to E5 in `validation/m6e_checks.py` (synthetic channels).",
        ("- **Reference:** BPSK / QPSK theory Q(sqrt(2 Eb/N0)); Monte Carlo error counts with "
         "binomial confidence; direct FIR convolution; resistive pad and Friis closed forms."),
        "- **Tolerance (stated before the run):** per row below, in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst difference | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass: stage E1 BER figures (semi-analytic and Monte Carlo) may feed "
         "design conclusions for linear channels with Gaussian noise referred to the input. "
         "Not covered: compression and other nonlinearity (stage C), phase noise, synchronisation "
         "loss of a real receiver (the reference receiver is data-aided), and envelope dynamics "
         "between switch states (quasi-static, stage B3)."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    raise SystemExit(main())
