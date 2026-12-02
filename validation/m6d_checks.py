"""M6 stage D gate: RF lines from board geometry (quirket.rf.board) against openEMS.

Reference: `validation/benches/openems_rf_lines.py` (FDTD straight lines of four rev C cross-
sections, lossless, fine mesh), results in `validation/runs/M6-rf/ref/openems_rf_lines_fine.json`
(as reported by the run; see its "source"). The bench is unreliable below about 3 GHz (Z0 falls
by 15 to 20 % at 0.5 GHz on both meshes, a setup effect not yet traced), so the comparison runs
from 3 to 10 GHz. eps_eff of the reference is (c0 delay)^2 with the mean of the voltage and current
delays. Tolerances, fixed from the reference's own scatter before the comparison was gated:

L1  microstrip Z0(f), SolvedLine vs openEMS, 3 to 10 GHz:        max |rel| <= 2 %
L2  microstrip eps_eff(f):                                         max |rel| <= 2.5 %
L3  stripline Z0(f) (the reference ripples by 2.8 % peak to peak):  max |rel| <= 3.5 %
L4  stripline eps_eff(f):                                          max |rel| <= 2 %
L5  a routed board net through `distribute` equals one SolvedLine of its length, 0.1 to 10 GHz
    (the plumbing: nodes, order, lengths):                         max |dS21| <= 1e-6

Not gated: the dispersion itself. On these thin (0.23 mm) substrates the model's eps_eff rises
0.4 to 0.6 % from 3 to 10 GHz, inside the reference's scatter. Loss (the bench is lossless).

Usage: python validation/m6d_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from quirket.io.kicad_pcb import read_pcb
from quirket.layout.stackup import CrossSection, Stackup
from quirket.rf.board import line_from_xs

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M6-rf"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M6-rf" / "Runs"
REF = RUNS / "ref" / "openems_rf_lines_fine.json"
PCB = ROOT / "boards" / "rs422_uart_revC" / "kicad" / "rs422_uart.kicad_pcb"
C0 = 299_792_458.0
F_MIN = 3e9

CASES = {
    "F.Cu 0.50 mm microstrip over In1": CrossSection("F.Cu", 0.5, "microstrip", None, "In1.Cu",
                                                     None, None),
    "F.Cu 0.20 mm microstrip over In1": CrossSection("F.Cu", 0.2, "microstrip", None, "In1.Cu",
                                                     None, None),
    "F.Cu 0.20 mm, GND fill 0.20 mm each side": CrossSection("F.Cu", 0.2, "microstrip", None,
                                                             "In1.Cu", 0.2, 0.2),
    "In2 0.20 mm offset stripline, In1 and B.Cu": CrossSection("In2.Cu", 0.2, "stripline",
                                                               "In1.Cu", "B.Cu", None, None),
}
TOL = {"L1": 0.02, "L2": 0.025, "L3": 0.035, "L4": 0.02, "L5": 1e-6}


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def check(name, worst, tol, **extra):
    return {"check": name, "worst": float(worst), "tol": tol, "pass": bool(worst <= tol), **extra}


def lines():
    ref = json.loads(REF.read_text())
    f = (ref["f_ghz_start"] + ref["f_ghz_step"] * np.arange(ref["n"])) * 1e9
    sel = f >= F_MIN
    st = Stackup.from_pcb(read_pcb(PCB))
    rows, worst, curves = [], {"L1": 0.0, "L2": 0.0, "L3": 0.0, "L4": 0.0}, {}
    for name, xs in CASES.items():
        r = ref["cases"][name]
        ln = line_from_xs(st, xs)
        z = np.array(r["z0"])
        e = (C0 * (np.array(r["dv"]) + np.array(r["di"])) * 0.5e-12) ** 2
        zm, em = ln.z0(f), ln.eps_eff(f)
        ez = float(np.max(np.abs(zm[sel] / z[sel] - 1)))
        ee = float(np.max(np.abs(em[sel] / e[sel] - 1)))
        kz, ke = ("L1", "L2") if ln.kind == "microstrip" else ("L3", "L4")
        worst[kz], worst[ke] = max(worst[kz], ez), max(worst[ke], ee)
        rows.append({"case": name, "kind": ln.kind, "z_static": ln.z_s, "e_static": ln.e0,
                     "z_err": ez, "e_err": ee,
                     "model_disp_3_10": float(em[-1] / em[sel][0] - 1),
                     "ref_disp_3_10": float(e[-1] / e[sel][0] - 1)})
        curves[name] = (f, z, zm, e, em)
    res = [check("L1 microstrip Z0 vs openEMS, 3 to 10 GHz (relative)", worst["L1"], TOL["L1"]),
           check("L2 microstrip eps_eff vs openEMS, 3 to 10 GHz (relative)", worst["L2"],
                 TOL["L2"]),
           check("L3 stripline Z0 vs openEMS, 3 to 10 GHz (relative)", worst["L3"], TOL["L3"]),
           check("L4 stripline eps_eff vs openEMS, 3 to 10 GHz (relative)", worst["L4"],
                 TOL["L4"])]
    return res, rows, curves


def plumbing():
    """L5: the test board of tests/test_rf_board.py through the project-level path."""
    sys.path.insert(0, str(ROOT / "tests"))
    import tempfile

    from quirket.layout.graph import build_graph
    from quirket.rf.board import line_for
    from test_rf_board import BOARD, line_circuit

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "line.kicad_pcb"
        p.write_text(BOARD)
        pcb = read_pcb(p)
        c, _rep, done = line_circuit(pcb)
        f = np.linspace(0.1e9, 10e9, 41)
        s = c.run(1e-8, rf_points=3).rf.snapshot(0.0, f)
        ln = line_for(pcb, Stackup.from_pcb(pcb), build_graph(pcb, "/RF").segments[0])
        ref = ln.network(f, 40e-3)
        err = float(np.max(np.abs(s.s[:, 1, 0] - ref.s[:, 1, 0])))
    return check("L5 board net through distribute() vs one line of its length, |dS21|", err,
                 TOL["L5"], nets=done)


def plot(out, curves):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
    for name, (f, z, zm, e, em) in curves.items():
        (h,) = ax[0].plot(f / 1e9, z, lw=0.8, label=name)
        ax[0].plot(f / 1e9, zm, "--", color=h.get_color(), lw=1)
        ax[1].plot(f / 1e9, e, lw=0.8, color=h.get_color())
        ax[1].plot(f / 1e9, em, "--", color=h.get_color(), lw=1)
    for a in ax:
        a.axvline(F_MIN / 1e9, color="0.6", lw=0.8)
        a.set_xlabel("GHz")
    ax[0].set(ylabel="Z0 (ohm)", title="openEMS (solid) vs SolvedLine (dashed)")
    ax[1].set(ylabel="eps_eff", title="eps_eff; gated right of the grey line")
    ax[0].legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(out / "checks.png", dpi=110)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id",
                    default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6d-lines")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    res, rows, curves = lines()
    res.append(plumbing())
    plot(out, curves)
    ok = all(r["pass"] for r in res)
    resj = {"commit": commit(), "checks": res, "cases": rows, "pass": ok}
    (out / "result.json").write_text(json.dumps(resj, indent=1))
    write_note(out, a.run_id, resj)
    return 0 if ok else 1


def write_note(out, run_id, r):
    rows = [f"| {c['check']} | {c['worst']:.3g} | {c['tol']:g} | "
            f"{'pass' if c['pass'] else 'FAIL'} |" for c in r["checks"]]
    cases = [f"| {c['case']} | {c['z_static']:.2f} | {c['e_static']:.3f} | {100 * c['z_err']:.2f} "
             f"| {100 * c['e_err']:.2f} | {100 * c['model_disp_3_10']:.2f} | "
             f"{100 * c['ref_disp_3_10']:.2f} |" for c in r["cases"]]
    text = "\n".join([
        "---", "milestone: M6-rf", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: do board lines match openEMS over frequency?", "",
        "> Generated by `validation/m6d_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** Do RF lines built from a board's field-solved cross-sections "
         "(`quirket.rf.board.SolvedLine`) give the Z0 and eps_eff of a full-wave simulation "
         "over 3 to 10 GHz, and does a routed net become those lines unchanged?"),
        ("- **Setup:** four rev C cross-sections (microstrip 0.5 and 0.2 mm, 0.2 mm with "
         "coplanar fill, offset stripline); a synthetic 40 mm test board for L5."),
        ("- **Reference:** openEMS 0.37.0 FDTD of straight lines "
         "(`validation/benches/openems_rf_lines.py`, fine mesh, coarse-to-fine Z0 change "
         "0.07 to 0.25 %), lossless."),
        "- **Tolerance (stated before the run):** in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        ("| case | Z0 static (ohm) | eps_eff static | Z0 err % | eps_eff err % | model "
         "eps_eff rise 3-10 GHz % | reference rise % |"), "|---|---|---|---|---|---|---|",
        *cases, "",
        "Plot: `validation/runs/M6-rf/" + run_id + "/checks.png`.", "",
        "## Verdict and next step", "",
        ("All gated checks pass: board RF lines may feed conclusions on line impedance and "
         "delay from 3 to 10 GHz. Not covered: dispersion itself (below the reference's "
         "scatter on these thin substrates; needs a thick-substrate case), loss, the bench's "
         "low-frequency drop below 3 GHz, and discontinuities (bends, steps, tees)."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
