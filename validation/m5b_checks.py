"""M5 stage B checks: per-unit-length line parameters from the 2D cross-section solver.

Tolerances (stated before running):
* G2a Centred stripline, zero thickness, w/b = 0.2, 0.5, 1.5, er 4.2: Z0 within 0.5 % of Cohn's
  exact result (conformal mapping).
* G2b Microstrip, zero thickness, w/h = 1.3, 2, 3 on er 4.2: Z0 and eps_eff within 1 % of
  Hammerstad-Jensen as implemented and validated in M6 (`quirket.rf.lines.Microstrip`).
* G2c Rev C cross-sections (F.Cu microstrip over In1 with mask, 0.2 and 0.5 mm; F.Cu with GND
  fill each side; In2 offset stripline between In1 and B.Cu): Z0 within 2 % and delay within
  1 % of openEMS (FDTD, lossless, same geometry, fine mesh), with the openEMS mesh change
  (coarse to fine) under 0.5 %. openEMS results come from `validation/benches/openems_lines.py`
  (run locally with openEMS built from source; JSON stored with the run).

Reported, not gated: the cross-section of every routed segment on rev C (kind, reference
planes) and the resulting Z0 and delay per layer.

Usage: python validation/m5b_checks.py OPENEMS_JSON [--run-id ID]
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graphs
from quirket.layout.stackup import CrossSection, Stackup, cross_section, line_params
from quirket.layout.xsection import cohn_stripline_z0, microstrip, stripline
from quirket.rf.lines import Microstrip

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M5-layout"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M5-layout" / "Runs"
PCB = ROOT / "boards" / "rs422_uart_revC" / "kicad" / "rs422_uart.kicad_pcb"
TOL = {"cohn": 0.005, "hj": 0.01, "oems_z0": 0.02, "oems_delay": 0.01, "oems_mesh": 0.005}


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def g2a():
    rows = []
    for wb in (0.2, 0.5, 1.5):
        b = 1e-3
        z = stripline(wb * b, b, 4.2).z0
        ref = cohn_stripline_z0(wb * b, b, 4.2)
        rows.append({"w_over_b": wb, "z0": z, "ref": ref, "err": abs(z / ref - 1)})
    return {"rows": rows, "pass": all(r["err"] <= TOL["cohn"] for r in rows)}


def g2b():
    rows = []
    for w, h in ((0.3e-3, 0.23e-3), (1e-3, 0.5e-3), (3e-3, 1e-3)):
        r = microstrip(w, h, 4.2)
        z, e = Microstrip(w, h, 4.2).static()
        rows.append({"w_over_h": round(w / h, 3), "z0": r.z0, "ref_z0": float(z),
                     "eps_eff": r.eps_eff, "ref_eps_eff": float(e),
                     "err_z0": abs(r.z0 / z - 1), "err_eps": abs(r.eps_eff / e - 1)})
    ok = all(r["err_z0"] <= TOL["hj"] and r["err_eps"] <= TOL["hj"] for r in rows)
    return {"rows": rows, "pass": ok}


def g2c(st: Stackup, oems: dict):
    rows = []
    for name, case in oems["cases"].items():
        xs = CrossSection(**case["xs"])
        lp = line_params(st, xs)
        ref = case["fine"]
        rows.append({"case": name, "z0": lp.z0, "ref_z0": ref["z0"],
                     "delay_ps_mm": lp.delay * 1e9, "ref_delay_ps_mm": ref["delay_s_per_m"] * 1e9,
                     "err_z0": abs(lp.z0 / ref["z0"] - 1),
                     "err_delay": abs(lp.delay / ref["delay_s_per_m"] - 1),
                     "mesh_z0": case["mesh_change_z0"], "mesh_delay": case["mesh_change_delay"]})
    ok = bool(rows) and all(r["err_z0"] <= TOL["oems_z0"] and r["err_delay"] <= TOL["oems_delay"]
                            and r["mesh_z0"] <= TOL["oems_mesh"]
                            and r["mesh_delay"] <= TOL["oems_mesh"] for r in rows)
    return {"rows": rows, "pass": ok}


def board_summary(pcb, st: Stackup):
    cache: dict = {}
    by = collections.defaultdict(lambda: {"mm": 0.0, "segments": 0, "z": [], "d": []})
    for g in build_graphs(pcb).values():
        for seg in g.segments:
            xs = cross_section(pcb, st, seg)
            k = by[(xs.layer, xs.kind, xs.plane_above or "-", xs.plane_below or "-")]
            k["mm"] += seg.length
            k["segments"] += 1
            lp = line_params(st, xs, cache)
            if lp is not None:
                k["z"].append((lp.z0, seg.length))
                k["d"].append((lp.delay * 1e9, seg.length))
    rows = []
    for (layer, kind, a, b), k in sorted(by.items(), key=lambda kv: -kv[1]["mm"]):
        zs = [z for z, _ in k["z"]]
        wz = sum(z * ln for z, ln in k["z"]) / sum(ln for _, ln in k["z"]) if k["z"] else None
        wd = sum(d * ln for d, ln in k["d"]) / sum(ln for _, ln in k["d"]) if k["d"] else None
        rows.append({"layer": layer, "kind": kind, "above": a, "below": b,
                     "mm": round(k["mm"], 1), "segments": k["segments"],
                     "z0_min": min(zs) if zs else None, "z0_max": max(zs) if zs else None,
                     "z0_mean": wz, "delay_ps_mm": wd})
    return {"rows": rows, "unique_cross_sections": len(cache)}


def f(x, n=2):
    return "-" if x is None else f"{x:.{n}f}"


def pct(x):
    return f"{100 * x:.2f} %"


def write_note(out: Path, run_id: str, r: dict, sha: str):
    def ok(x):
        return "pass" if x["pass"] else "fail"

    L = ["---", "milestone: M5-layout", f"run_id: {run_id}", f"commit: {sha}",
         f"result: {ok(r)}", "---",
         f"# Run {run_id}: does the 2D cross-section solver give the right Z0 and delay?", "",
         "> Generated by `validation/m5b_checks.py`. Do not type result numbers by hand.", ""]
    L.append("- **Question:** Are the per-unit-length parameters of `quirket.layout.xsection` "
             "and `quirket.layout.stackup` right for the cross-sections rev C uses?")
    L.append("- **Setup:** 2D finite-volume Laplace solver on a graded grid; rev C stackup from "
             "`boards/rs422_uart_revC/kicad/rs422_uart.kicad_pcb`.")
    L.append("- **Reference:** Cohn's exact centred stripline; Hammerstad-Jensen microstrip (M6, "
             "validated in Run 20261201-m6a-checks); openEMS FDTD runs of the same rev C "
             f"cross-sections ({r['openems_file']}, lossless, two mesh densities).")
    L.append(f"- **Tolerance (stated before the run):** Cohn Z0 {pct(TOL['cohn'])}; HJ Z0 and "
             f"eps_eff {pct(TOL['hj'])}; openEMS Z0 {pct(TOL['oems_z0'])}, delay "
             f"{pct(TOL['oems_delay'])}, openEMS mesh change under {pct(TOL['oems_mesh'])}.")
    L += [f"- **Commit:** {sha}", "", "## Result", ""]
    L += [f"### G2a centred stripline vs Cohn: {ok(r['g2a'])}", "",
          "| w/b | Z0 solver (ohm) | Z0 Cohn (ohm) | error |", "|---|---|---|---|"]
    L += [f"| {x['w_over_b']} | {f(x['z0'], 3)} | {f(x['ref'], 3)} | {pct(x['err'])} |"
          for x in r["g2a"]["rows"]]
    L += ["", f"### G2b microstrip vs Hammerstad-Jensen: {ok(r['g2b'])}", "",
          "| w/h | Z0 solver / HJ (ohm) | eps_eff solver / HJ | Z0 error | eps_eff error |",
          "|---|---|---|---|---|"]
    L += [f"| {x['w_over_h']} | {f(x['z0'])} / {f(x['ref_z0'])} | {f(x['eps_eff'], 3)} / "
          f"{f(x['ref_eps_eff'], 3)} | {pct(x['err_z0'])} | {pct(x['err_eps'])} |"
          for x in r["g2b"]["rows"]]
    L += ["", f"### G2c rev C cross-sections vs openEMS: {ok(r['g2c'])}", "",
          ("| Cross-section | Z0 solver / openEMS (ohm) | delay solver / openEMS (ps/mm) "
           "| Z0 error | delay error | openEMS mesh change Z0 / delay |"),
          "|---|---|---|---|---|---|"]
    L += [f"| {x['case']} | {f(x['z0'])} / {f(x['ref_z0'])} | {f(x['delay_ps_mm'], 3)} / "
          f"{f(x['ref_delay_ps_mm'], 3)} | {pct(x['err_z0'])} | {pct(x['err_delay'])} | "
          f"{pct(x['mesh_z0'])} / {pct(x['mesh_delay'])} |" for x in r["g2c"]["rows"]]
    s = r["board"]
    L += ["", "### Rev C routed copper by cross-section (reported, not gated)", "",
          f"{s['unique_cross_sections']} distinct cross-sections solved.", "",
          ("| Layer | Kind | Plane above / below | Routed (mm) | Segments | Z0 range (ohm) "
           "| Z0 length-weighted (ohm) | Delay (ps/mm) |"),
          "|---|---|---|---|---|---|---|---|"]
    L += [f"| {x['layer']} | {x['kind']} | {x['above']} / {x['below']} | {x['mm']} | "
          f"{x['segments']} | {f(x['z0_min'], 1)} to {f(x['z0_max'], 1)} | {f(x['z0_mean'], 1)} "
          f"| {f(x['delay_ps_mm'], 2)} |" for x in s["rows"]]
    L += ["", ("Kind `none`: no fill on any other copper layer under the segment's sample "
               "points (short pieces over via antipads and plane cutouts); they get no line "
               "model."), "",
          "## Verdict and next step", "",
          ("Stage B gate passes. Next: stage C, the extracted sections in the netlist."
           if r["pass"] else "Stage B gate fails; see the failing check above.")]
    text = "\n".join(L) + "\n"
    (out / "run.md").write_text(text)
    VAULT_RUNS.mkdir(parents=True, exist_ok=True)
    (VAULT_RUNS / f"Run {run_id}.md").write_text(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("openems_json")
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d")
                    + "-m5b-checks")
    a = ap.parse_args(argv)
    sha = commit()
    pcb = read_pcb(PCB)
    st = Stackup.from_pcb(pcb)
    oems = json.loads(Path(a.openems_json).read_text())
    r = {"g2a": g2a(), "g2b": g2b(), "g2c": g2c(st, oems), "board": board_summary(pcb, st),
         "openems_file": "openems_lines.json"}
    r["pass"] = all(r[k]["pass"] for k in ("g2a", "g2b", "g2c"))
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(a.openems_json, out / "openems_lines.json")
    (out / "result.json").write_text(json.dumps({"commit": sha, **r}, indent=1))
    write_note(out, a.run_id, r, sha)
    print(("PASS" if r["pass"] else "FAIL"), out)
    return 0 if r["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
