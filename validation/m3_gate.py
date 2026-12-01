"""M3 gate checks that run without the real rev C project.

Tolerances (stated before running):
* Robustness: every KiCad demo project that has a schematic imports through kicad-cli and the
  default rules with no exception; every component is mapped or flagged with a reason.
* PCB reader: on every demo board, every pad KiCad flashes in its Gerber X2 output is found by
  ``read_pcb`` at the same ref and pin, within 0.001 mm, with the same net.
* Cross-check: the schematic-to-board check on each demo lists only real differences (reported,
  not judged), and it catches a renamed net and a short on a copy of a demo board.
* Rev C: the M2 gate passes with the generic rules (no rev C rule list).

Rev C's own project is not in the repo yet; those targets stay open (see the milestone note).

Usage: python validation/m3_gate.py [--run-id ID] [--demos DIR]
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from quirket.io.kicad import build_circuit, find_kicad_cli, read_project
from quirket.io.kicad_pcb import crosscheck, read_pcb
from quirket.library import default_rules

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M3-kicad-import"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M3-kicad-import" / "Runs"
sys.path.insert(0, str(ROOT / "validation" / "benches"))
sys.path.insert(0, str(ROOT / "validation"))
import pcb_vs_gerber


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def kicad_version():
    try:
        return subprocess.check_output([find_kicad_cli(), "version"], text=True).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def import_check(pro: Path):
    sch = pro.with_suffix(".kicad_sch")
    if not sch.exists():
        return {"project": pro.name, "skipped": "no root schematic (board-only demo)"}
    try:
        nl = read_project(pro)
        _, rows = build_circuit(nl, default_rules())
    except Exception as e:  # noqa: BLE001
        return {"project": pro.name, "error": f"{type(e).__name__}: {e}", "pass": False}
    flags: dict[str, int] = {}
    for r in rows:
        if not r.blocks:
            key = "no model in the part library" if r.flag.startswith("no model") else r.flag
            flags[key] = flags.get(key, 0) + 1
    silent = [r.ref for r in rows if not r.blocks and not r.flag]
    return {"project": pro.name, "components": len(rows),
            "mapped": sum(1 for r in rows if r.blocks), "flags": flags, "silent": silent,
            "pass": not silent}


def broken_copy_check(board: Path, pro: Path):
    nl = read_project(pro)
    pcb = read_pcb(board)
    base = crosscheck(nl, pcb)
    # rename one named net on one pad; then put a pad of another net onto that net (a short)
    fp, i, pad = next((f, i, p) for f in pcb.footprints.values() for i, p in enumerate(f.pads)
                      if p.net and not p.net.startswith(("Net-(", "unconnected-")))
    fp.pads[i] = dataclasses.replace(pad, net=pad.net + "_RENAMED")
    renamed = crosscheck(nl, pcb)
    caught_rename = any(m[0] == fp.ref and m[1] == pad.number for m in renamed.pin_mismatch)
    fp.pads[i] = pad
    fp2, j, pad2 = next((f, j, p) for f in pcb.footprints.values() for j, p in enumerate(f.pads)
                        if p.net and p.net != pad.net and not p.net.startswith("unconnected-"))
    fp2.pads[j] = dataclasses.replace(pad2, net=pad.net)
    shorted = crosscheck(nl, pcb)
    caught_short = any(m[0] == fp2.ref and m[1] == pad2.number for m in shorted.pin_mismatch)
    return {"board": board.name, "baseline_clean": base.clean,
            "renamed": f"{fp.ref}.{pad.number} {pad.net!r}", "caught_rename": caught_rename,
            "shorted": f"{fp2.ref}.{pad2.number} {pad2.net!r} -> {pad.net!r}",
            "caught_short": caught_short, "pass": caught_rename and caught_short}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m3-gate")
    ap.add_argument("--demos", default="/usr/share/kicad/demos")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    demos = Path(a.demos)
    pros = sorted(demos.rglob("*.kicad_pro"))
    boards = sorted(p for p in demos.rglob("*.kicad_pcb"))

    imports = [import_check(p) for p in pros]
    gerber = []
    with tempfile.TemporaryDirectory() as tmp:
        for b in boards:
            try:
                gerber.append(pcb_vs_gerber.check(b, Path(tmp)))
            except Exception as e:  # noqa: BLE001
                gerber.append({"board": b.name, "error": str(e), "pass": False})
    cross = []
    for b in boards:
        pro = b.with_suffix(".kicad_pro")
        if pro.exists() and pro.with_suffix(".kicad_sch").exists():
            cc = crosscheck(read_project(pro), read_pcb(b))
            cross.append({"board": b.name, "clean": cc.clean, "report": cc.report()})
    broken = broken_copy_check(demos / "pic_programmer" / "pic_programmer.kicad_pcb",
                               demos / "pic_programmer" / "pic_programmer.kicad_pro")

    import m2_gate

    m2_gate.main(["--run-id", "scratch-m3-revc"])
    m2 = json.loads((m2_gate.RUNS / "scratch-m3-revc" / "result.json").read_text())

    ok_imp = all(r.get("pass", True) for r in imports)
    ok_ger = all(r["pass"] for r in gerber)
    res = {"commit": commit(), "kicad": kicad_version(), "imports": imports, "gerber": gerber,
           "crosscheck": cross, "broken_copy": broken, "revc_m2": m2,
           "pass_import": ok_imp, "pass_pcb": ok_ger, "pass_crosscheck": broken["pass"],
           "pass_revc": m2["pass"]}
    res["pass"] = bool(ok_imp and ok_ger and broken["pass"] and m2["pass"])
    (out / "result.json").write_text(json.dumps(res, indent=1))
    write_note(out, a.run_id, res)
    return 0 if res["pass"] else 1


def write_note(out, run_id, res):
    n_pads = sum(r.get("flashed_pads", 0) for r in res["gerber"])
    worst = max((r.get("worst_mm", 0) for r in res["gerber"]), default=0)
    done = [r for r in res["imports"] if "components" in r]
    lines = ["---", "milestone: M3-kicad-import", f"run_id: {run_id}", f"commit: {res['commit']}",
             f"result: {'pass' if res['pass'] else 'fail'} (checks without the real rev C)",
             "---", (f"# Run {run_id}: do KiCad projects import, and does the PCB reader agree "
                    "with KiCad?"), "",
             "> Generated by `validation/m3_gate.py`. Do not type result numbers by hand.", "",
             ("- **Question:** Do real KiCad projects import with every part mapped or flagged, "
              "does `read_pcb` put every pad where KiCad does, and does the schematic-to-board "
              "cross-check catch broken boards?"),
             (f"- **Setup:** {res['kicad']} demo projects (`kicad-demos` package): "
              f"{len(res['imports'])} projects, {len(res['gerber'])} boards."),
             ("- **Reference:** KiCad's own outputs: `kicad-cli sch export netlist` for the "
              "schematics and Gerber X2 pad flashes (`%TO.P`, `%TO.N`) for the boards."),
             ("- **Tolerance (stated before the run):** no exception and no silent part on "
              "import; every flashed pad found within 0.001 mm with the same net; a renamed "
              "net and a short both caught; the M2 gate passes with the generic rules."),
             f"- **Commit:** {res['commit']}", "", "## Result", "",
             (f"- Import: {'pass' if res['pass_import'] else 'FAIL'}, {len(done)} projects "
              f"with schematics, {sum(r['components'] for r in done)} components, "
              f"{sum(r['mapped'] for r in done)} mapped to blocks, the rest flagged."),
             (f"- PCB reader vs Gerber X2: {'pass' if res['pass_pcb'] else 'FAIL'}, "
              f"{n_pads} flashed pads, worst position error {worst:.2e} mm."),
             (f"- Cross-check on a broken copy of {res['broken_copy']['board']}: renamed "
              f"{res['broken_copy']['renamed']} caught: {res['broken_copy']['caught_rename']}; "
              f"short {res['broken_copy']['shorted']} caught: "
              f"{res['broken_copy']['caught_short']}."),
             (f"- Rev C (reconstructed netlist) M2 gate with the generic rules: "
              f"{'pass' if res['pass_revc'] else 'FAIL'}, traffic current "
              f"{res['revc_m2']['i_traffic_A'] * 1e3:.1f} mA."), "",
             "| project | components | mapped | flagged, by reason |", "|---|---|---|---|"]
    for r in res["imports"]:
        if "components" in r:
            fl = "; ".join(f"{k} ({v})" for k, v in sorted(r["flags"].items(),
                                                           key=lambda kv: -kv[1]))
            lines.append(f"| {r['project']} | {r['components']} | {r['mapped']} | {fl} |")
        else:
            lines.append(f"| {r['project']} | - | - | {r.get('skipped') or r.get('error')} |")
    lines += ["", "| board | flashed pads | worst error (mm) | pass |", "|---|---|---|---|"]
    for r in res["gerber"]:
        lines.append(f"| {r['board']} | {r.get('flashed_pads', '-')} | "
                     f"{r.get('worst_mm', 0):.2e} | {'yes' if r['pass'] else 'NO'} |")
    lines += ["", ("Schematic-to-board differences on the unmodified demos (facts about the "
                   "demos, reported, not judged):"), ""]
    for r in res["crosscheck"]:
        lines.append(f"- {r['board']}: {'; '.join(r['report'].splitlines()[:3])}")
    lines += ["", "## Verdict and next step", "",
              ("Checks pass. Open: import the real rev C project, rerun the M2 gate on it and "
               "run the cross-check on its board." if res["pass"]
               else "Not passed; see FAIL lines.")]
    text = "\n".join(lines) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
