"""M3 gate on the real rev C project (boards/rs422_uart_revC/kicad, KiCad 9).

Tolerances (stated before running):
* Import: every part maps to blocks or carries a flag with a reason; no board-specific Python
  (the setup is boards/rs422_uart_revC/quirket.toml).
* Cross-check: schematic netlist and .kicad_pcb agree (fiducials, which have no net, aside).
* PCB reader: every pad flashed in the fab Gerbers (KiCad 9 X2 output, committed under
  kicad/fab_gerbers_cu/) found at the same ref, pin and net within 0.001 mm.
* Pair lengths: routed P-minus-N length of all 16 pairs within 0.01 mm of the board's own
  build/pair_skew.txt (written by the design's length-matching script).
* Channels: on all 8 channels the far end decodes exactly what the MCU sent and the MCU decodes
  exactly what the far end sent (0 bit errors, 0 framing errors).
* Supply: shield 5 V average over the traffic window within +/-20 % of the design review's
  ~300 mA (finding 2: "Up to about 300 mA from the Mega's 5 V with all 8 TX pairs terminated").
* DE (D40) low, a second run: the AM26C31 outputs are high impedance (SLLS103P table 7-1), so
  no far end decodes a byte, every far receiver input stays at its idle bias (at least
  +0.2 V, the AM26C32 VIT+), and all 8 receive channels still decode with 0 errors.

Usage: python validation/revc_gate.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from quirket.digital import bit_errors
from quirket.io.kicad import report_table
from quirket.io.kicad_pcb import crosscheck, read_pcb
from quirket.project import load

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / "boards" / "rs422_uart_revC"
RUNS = ROOT / "validation" / "runs" / "M3-kicad-import"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M3-kicad-import" / "Runs"
ESTIMATE_A, TOL = 0.300, 0.20
sys.path.insert(0, str(ROOT / "validation" / "benches"))
import pcb_vs_gerber


def commit():
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def gerber_check(pcb):
    pads = {}
    for f in pcb.footprints.values():
        for p in f.pads:
            pads.setdefault((f.ref, p.number), []).append(p)
    n, worst, bad = 0, 0.0, []
    for g in sorted((BOARD / "kicad" / "fab_gerbers_cu").glob("*")):
        for ref, pin, net, x, y in pcb_vs_gerber.gerber_pads(g):
            n += 1
            c = pads.get((ref, pin))
            if not c:
                bad.append(f"{ref}.{pin} missing")
                continue
            d = min(math.hypot(p.cx - x, p.cy - y) for p in c)
            worst = max(worst, d)
            if d > pcb_vs_gerber.TOL_MM or all(pcb_vs_gerber._unescape(p.net) != net for p in c):
                bad.append(f"{ref}.{pin}")
    return {"pads": n, "worst_mm": worst, "bad": bad, "pass": n > 0 and not bad}


def skew_check(pcb):
    rows, worst = [], 0.0
    for line in (BOARD / "kicad" / "build" / "pair_skew.txt").read_text().splitlines():
        name, _before, after = line.split()
        ours = pcb.routed_length(f"/{name}_P") - pcb.routed_length(f"/{name}_N")
        worst = max(worst, abs(ours - float(after)))
        rows.append({"pair": name, "design_mm": float(after), "quirket_mm": round(ours, 4),
                     "length_P_mm": round(pcb.routed_length(f"/{name}_P"), 3)})
    return {"pairs": rows, "worst_mm": worst, "pass": worst <= 0.01}


def de_low_check(t0, t_end):
    """Second run with the sketch holding DE (D40) low: drivers off, receive path unaffected."""
    pr = load(BOARD)
    for fx in pr.config["fixture"]:
        if fx["type"] == "arduino_mega":
            fx["gpio"] = {"D40": "low"}
    circuit, r = pr.run()
    mcu = r.block("MEGA")
    far_bytes = {ch: len(r.block(f"F{ch}RX").received) for ch in range(1, 9)}
    rx_ok = all(bit_errors(circuit.data[ch], bytes(u.received))[0] == 0
                and len(u.received) == len(circuit.data[ch]) and u.framing_errors == 0
                for ch, u in enumerate(mcu.channels(), start=1))
    v_min = min((r.v(f"F{ch}_RA") - r.v(f"F{ch}_RB")).min for ch in range(1, 9))
    i_traffic = r.supply_current("V5", t0, t_end)
    ok = not any(far_bytes.values()) and v_min >= 0.2 and rx_ok
    return {"far_bytes": far_bytes, "far_vid_min_V": v_min, "rx_ok": rx_ok,
            "i_traffic_A": i_traffic, "de_level": r.d("DE").events[-1][1], "pass": bool(ok)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-revc-gate")
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    pr = load(BOARD)
    circuit, r = pr.run()
    pcb = read_pcb(pr.file("pcb"))
    cc = crosscheck(pr.netlist, pcb)
    silent = [x.ref for x in pr.rows if not x.blocks and not x.flag]
    mcu = r.block("MEGA")
    chans, ok_ch = [], True
    for ch, u in enumerate(mcu.channels(), start=1):
        far = r.block(f"F{ch}RX")
        e_out, n_out = bit_errors(circuit.data[ch], bytes(far.received))
        e_in, n_in = bit_errors(circuit.data[ch], bytes(u.received))
        fe = u.framing_errors + far.framing_errors
        chans.append({"channel": ch, "uart": f"{type(u).__name__} {u.txd_name}/{u.rxd_name}",
                      "baud_error": u.baud_error, "tx": f"{e_out}/{n_out}", "rx": f"{e_in}/{n_in}",
                      "framing_errors": fe})
        ok_ch &= e_out == 0 and e_in == 0 and fe == 0
    t0 = float(pr.config["bench"]["prbs_loopback"]["stimulus"]["MEGA"]["start"])
    t_end = max(max(t for t, _ in u.bits) for u in mcu.channels()) + 1 / pr.baud
    i_idle = r.supply_current("V5", 2e-6, t0 - 1e-6)
    i_traffic = r.supply_current("V5", t0, t_end)
    groups: dict[str, float] = {}
    for blk, i in r.supply_breakdown("+5V", t0, t_end).items():
        key = blk.split(".")[0]
        val = next((c.value for ref, c in pr.netlist.components.items() if ref == key), "")
        if key.startswith("R") and val == "1k" and key != "R10":
            key = "RX idle bias (1 k)"
        elif key.startswith("C"):
            key = "capacitors"
        elif key in ("R10", "D1"):
            key = "LED (R10, D1)"
        groups[key] = groups.get(key, 0.0) + i
    groups = {k: v for k, v in sorted(groups.items(), key=lambda kv: -kv[1]) if abs(v) > 1e-6}
    ger, skew = gerber_check(pcb), skew_check(pcb)
    ok_sup = abs(i_traffic - ESTIMATE_A) <= TOL * ESTIMATE_A
    de = de_low_check(t0, t_end)

    w = -r.i("V5")
    fig, ax = plt.subplots(2, 1, figsize=(9, 6))
    ax[0].plot(w.t * 1e6, w.y * 1e3, lw=0.6)
    ax[0].axhline(ESTIMATE_A * 1e3, color="k", ls="--", lw=0.8, label="design review ~300 mA")
    ax[0].axhline(i_traffic * 1e3, color="C1", lw=0.8, label=f"traffic average {i_traffic * 1e3:.0f} mA")
    ax[0].set_xlabel("time (us)")
    ax[0].set_ylabel("shield 5 V current (mA)")
    ax[0].legend(loc="lower right", fontsize=8)
    ax[1].barh(list(groups), [v * 1e3 for v in groups.values()])
    ax[1].invert_yaxis()
    ax[1].set_xlabel("average current from +5V during traffic (mA)")
    fig.tight_layout()
    fig.savefig(out / "supply.png", dpi=110)
    plt.close(fig)

    res = {"commit": commit(), "setup": str(pr.path.relative_to(ROOT)),
           "netlist_tool": pr.netlist.comment, "mapping": [x.__dict__ for x in pr.rows],
           "silent": silent, "pulls": pr.pulls, "crosscheck": cc.report(),
           "crosscheck_clean": cc.clean, "gerber": ger, "skew": skew, "channels": chans,
           "i_idle_A": i_idle, "i_traffic_A": i_traffic, "groups_A": groups,
           "stats": r.stats, "de_low": de}
    res["pass_import"] = not silent
    res["pass_channels"] = bool(ok_ch)
    res["pass_supply"] = bool(ok_sup)
    res["pass"] = bool(not silent and cc.clean and ger["pass"] and skew["pass"] and ok_ch
                       and ok_sup and de["pass"])
    (out / "result.json").write_text(json.dumps(res, indent=1, default=str))
    (out / "mapping.md").write_text(report_table(pr.rows) + "\n")
    write_note(out, a.run_id, res)
    return 0 if res["pass"] else 1


def write_note(out, run_id, res):
    yes = lambda ok: "pass" if ok else "FAIL"
    flags: dict[str, list] = {}
    for m in res["mapping"]:
        if not m["blocks"]:
            flags.setdefault(m["flag"], []).append(m["ref"])
    lines = ["---", "milestone: M3-kicad-import", f"run_id: {run_id}", f"commit: {res['commit']}",
             f"result: {yes(res['pass']).lower()}", "---",
             f"# Run {run_id}: does the real rev C import, agree with its layout and simulate?", "",
             "> Generated by `validation/revc_gate.py`. Do not type result numbers by hand.", "",
             ("- **Question:** Does Sam's rev C KiCad 9 project import with no board-specific "
              "Python, agree with its own layout, carry data on all 8 channels and draw about "
              "the design review's 300 mA?"),
             (f"- **Setup:** `{res['setup']}` (netlist from {res['netlist_tool']}); Arduino Mega "
              "fixture on header A1 (CH1-3 Serial1-3, CH4-8 soft UART), far end per channel "
              "10 m lossless cable to a 120 ohm + 1 k biased AM26C32 and an AM26C31 driving "
              "back, 4 PRBS bytes each way at 115.2 kbit/s. DE (D40) left as an input, so "
              "R9 enables the drivers; the second run drives it low."),
             ("- **Reference:** the design's own fab Gerbers (X2 pad attributes) and "
              "`build/pair_skew.txt`; the design review's ~300 mA (finding 2)."),
             ("- **Tolerance (stated before the run):** no silent part; cross-check clean; pads "
              "within 0.001 mm with the same net; pair skews within 0.01 mm; 0 bit and framing "
              "errors; traffic average within +/-20 % of 300 mA; with DE low no far-end byte, "
              "far receiver inputs >= 0.2 V, receive channels clean."),
             f"- **Commit:** {res['commit']}", "", "## Result", "",
             (f"- Import: {yes(res['pass_import'])}, {len(res['mapping'])} parts, "
              f"{sum(1 for m in res['mapping'] if m['blocks'])} mapped; pull resistors made "
              f"digital pulls: {', '.join(res['pulls']) or 'none'}. Table `mapping.md`."),
             f"- Cross-check: {yes(res['crosscheck_clean'])} ({res['crosscheck']}).",
             (f"- PCB reader vs fab Gerbers: {yes(res['gerber']['pass'])}, "
              f"{res['gerber']['pads']} pads, worst {res['gerber']['worst_mm']:.1e} mm."),
             (f"- Pair skew vs `pair_skew.txt`: {yes(res['skew']['pass'])}, 16 pairs, worst "
              f"difference {res['skew']['worst_mm']:.1e} mm."),
             f"- Channels: {yes(res['pass_channels'])}.",
             (f"- DE (D40) low: {yes(res['de_low']['pass'])}. Bytes decoded at the far ends "
              f"{sum(res['de_low']['far_bytes'].values())}; lowest far receiver input "
              f"{res['de_low']['far_vid_min_V']:.3f} V (idle bias, needs >= 0.2 V); receive "
              f"channels {'all clean' if res['de_low']['rx_ok'] else 'ERRORS'}; shield 5 V "
              f"{res['de_low']['i_traffic_A'] * 1e3:.1f} mA over the same window."),
             (f"- Shield 5 V: idle {res['i_idle_A'] * 1e3:.1f} mA, traffic "
              f"{res['i_traffic_A'] * 1e3:.1f} mA against ~300 mA: {yes(res['pass_supply'])}. "
              "Plot `supply.png`."), "",
             "Flagged parts:", ""]
    lines += [f"- {', '.join(refs)}: {flag}" for flag, refs in flags.items()]
    lines += ["", "| channel | UART | baud error | TX bits wrong | RX bits wrong | framing |",
              "|---|---|---|---|---|---|"]
    for c in res["channels"]:
        lines.append(f"| {c['channel']} | {c['uart']} | {c['baud_error'] * 100:+.2f} % | "
                     f"{c['tx']} | {c['rx']} | {c['framing_errors']} |")
    lines += ["", "| part group | mA from +5V (traffic) |", "|---|---|"]
    lines += [f"| {k} | {v * 1e3:.2f} |" for k, v in res["groups_A"].items()]
    lines += ["", "| pair | routed P length (mm) | P minus N, design (mm) | P minus N, Quirket (mm) |",
              "|---|---|---|---|"]
    lines += [f"| {p['pair']} | {p['length_P_mm']:.3f} | {p['design_mm']:+.3f} | "
              f"{p['quirket_mm']:+.3f} |" for p in res["skew"]["pairs"]]
    lines += ["", "## Verdict and next step", "",
              ("Gate passed on the real rev C." if res["pass"] else "Gate not passed; see FAIL.")]
    text = "\n".join(lines) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
