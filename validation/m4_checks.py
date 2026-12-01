"""M4 checks: the viewer shows what the results file holds, and highlights exactly a net's copper.

Tolerances (stated before running):
* Highlight: for every board net of the run, adding it as a waveform row draws every one of its
  pads in the row colour on the board canvas, and no pad of any other net in that colour
  (pixel read inside each pad, headless Chromium).
* Board items: for every net, the server's highlight set equals ``Pcb.net_items`` for that net.
* Values: the viewer's data endpoint returns the stored samples exactly when zoomed in, and
  per-pixel min/max equal to the stored samples' min/max in each pixel column when zoomed out.
* Speed: with the 16 channel pair nets displayed, a waveform redraw and a board redraw each take
  under 50 ms (median of 15).

Board: the real rev C (KiCad 9 project in boards/rs422_uart_revC/kicad/).

Usage: python validation/m4_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np

from quirket.io.kicad import net_name
from quirket.io.kicad_pcb import read_pcb
from quirket.project import load as load_project
from quirket.results import load as load_result
from quirket.viewer import ViewerData, serve

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M4-viewer"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M4-viewer" / "Runs"
BOARD = ROOT / "boards" / "rs422_uart_revC"
MAX_MS = 50.0


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def value_checks(data: ViewerData, nets):
    res = data.res
    worst_raw = worst_mm = 0.0
    for net in nets:
        w = res.v(net)
        # zoomed in: 200 samples around the middle, raw
        k = len(w.t) // 2
        t0, t1 = w.t[k - 100], w.t[k + 100]
        d = data.wave(net, t0, t1, 1000)
        assert d["kind"] == "analog", d["kind"]
        i0 = int(np.searchsorted(w.t, t0, "right")) - 1
        ref = w.y[i0:i0 + len(d["y"])]
        worst_raw = max(worst_raw, float(np.max(np.abs(np.asarray(d["y"]) - ref))))
        # zoomed out: whole run in 300 columns
        d = data.wave(net, float(w.t[0]), float(w.t[-1]), 300)
        assert d["kind"] == "minmax", d["kind"]
        starts = np.searchsorted(w.t, d["t"], "left")
        ends = list(starts[1:]) + [len(w.t)]
        for s, e, lo, hi in zip(starts, ends, d["lo"], d["hi"], strict=True):
            seg = w.y[s:e]
            worst_mm = max(worst_mm, abs(seg.min() - lo), abs(seg.max() - hi))
        if not (np.isclose(min(d["lo"]), w.y.min()) and np.isclose(max(d["hi"]), w.y.max())):
            worst_mm = max(worst_mm, 1.0)
    return {"nets": len(nets), "worst_raw_V": worst_raw, "worst_minmax_V": float(worst_mm),
            "pass": worst_raw == 0.0 and worst_mm == 0.0}


def item_checks(data: ViewerData, pcb):
    bad = []
    for bn, sn in data.board_to_sim.items():
        got = data.highlight(sn)
        it = pcb.net_items(bn)
        want = sorted(f"{d.ref}.{d.number}" for d in it["pads"])
        if got["pads"] != want or got["tracks"] != len(it["tracks"]) \
                or got["vias"] != len(it["vias"]) or got["zones"] != len(it["zones"]):
            bad.append(sn)
    return {"nets": len(data.board_to_sim), "mismatched": bad, "pass": not bad}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m4-checks")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    pr = load_project(BOARD)
    with tempfile.TemporaryDirectory() as tmp:
        qres = Path(tmp) / "revc.qres"
        pr.run(save_to=qres)
        res = load_result(qres)
        pcb = read_pcb(pr.file("pcb"))
        data = ViewerData(res, pcb, title="rev C")
        board_nets = sorted(set(data.board_to_sim.values()))
        analog_nets = [n for n in board_nets if n != "GND" and not res.is_digital(n)]
        vals = value_checks(data, analog_nets)
        items = item_checks(data, pcb)
        srv, url = serve(data, open_browser=False, block=False)
        nets_file = Path(tmp) / "nets.json"
        nets_file.write_text(json.dumps(board_nets))
        bjson = Path(tmp) / "browser.json"
        subprocess.run(["node", str(ROOT / "validation" / "benches" / "viewer_check.js"), url,
                        str(nets_file), str(bjson), str(out / "viewer.png")], check=True,
                       cwd=ROOT, timeout=900)
        srv.shutdown()
        browser = json.loads(bjson.read_text())
    hl = browser["results"]
    hl_fail = [r for r in hl if r["litOwn"] != r["own"] or r["litOther"] or r["own"] == 0]
    tm = browser["timing"]
    ok_hl = not hl_fail and not browser["errors"]
    ok_tm = tm["waves_ms"] < MAX_MS and tm["board_ms"] < MAX_MS
    resj = {"commit": commit(), "pcb": str(pr.file("pcb").relative_to(ROOT)),
            "values": vals, "items": items, "highlight": hl, "highlight_failures": hl_fail,
            "timing": tm, "browser_errors": browser["errors"], "pass_values": vals["pass"],
            "pass_items": items["pass"], "pass_highlight": ok_hl, "pass_timing": ok_tm}
    resj["pass"] = bool(vals["pass"] and items["pass"] and ok_hl and ok_tm)
    (out / "result.json").write_text(json.dumps(resj, indent=1))
    write_note(out, a.run_id, resj, net_name)
    return 0 if resj["pass"] else 1


def write_note(out, run_id, r, _):
    pads = sum(x["own"] for x in r["highlight"])
    lines = ["---", "milestone: M4-viewer", f"run_id: {run_id}", f"commit: {r['commit']}",
             f"result: {'pass' if r['pass'] else 'fail'}", "---",
             (f"# Run {run_id}: does the viewer highlight exactly a net's copper and show the "
              "stored values?"), "",
             "> Generated by `validation/m4_checks.py`. Do not type result numbers by hand.", "",
             ("- **Question:** Does adding a net light up all of its pads and none of any other "
              "net's, do the plotted values equal the results file, and is redraw fast enough?"),
             (f"- **Setup:** rev C run from `boards/rs422_uart_revC/quirket.toml`, board "
              f"`{r['pcb']}` (real rev C layout, 4 layers), headless Chromium 1500x900."),
             ("- **Reference:** the PCB file's own net membership (`Pcb.net_items`) and the "
              "stored samples in the `.qres` file."),
             ("- **Tolerance (stated before the run):** every pad of the net drawn in the row "
              "colour and no other pad; zoomed-in values exact; per-column min/max exact; "
              f"median redraw under {MAX_MS:.0f} ms with 16 rows."),
             f"- **Commit:** {r['commit']}", "", "## Result", "",
             (f"- Highlight (canvas pixels): {'pass' if r['pass_highlight'] else 'FAIL'}, "
              f"{len(r['highlight'])} nets, {pads} pad checks, failures: "
              f"{[x['net'] for x in r['highlight_failures']] or 'none'}; browser errors: "
              f"{r['browser_errors'] or 'none'}."),
             (f"- Board items per net (server): {'pass' if r['pass_items'] else 'FAIL'}, "
              f"{r['items']['nets']} nets."),
             (f"- Values: {'pass' if r['pass_values'] else 'FAIL'}, {r['values']['nets']} nets, "
              f"worst raw difference {r['values']['worst_raw_V']:.3g} V, worst min/max "
              f"difference {r['values']['worst_minmax_V']:.3g} V."),
             (f"- Redraw with {r['timing']['rows']} rows: waveforms "
              f"{r['timing']['waves_ms']:.1f} ms, board {r['timing']['board_ms']:.1f} ms: "
              f"{'pass' if r['pass_timing'] else 'FAIL'}."), "",
             "Screenshot: `viewer.png`.", "", "## Verdict and next step", "",
             ("Checks pass on the real rev C board." if r["pass"]
              else "Not passed; see FAIL lines.")]
    text = "\n".join(lines) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
