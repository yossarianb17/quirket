"""M2 gate: the rev C board imports, every part maps or is flagged, all 8 channels carry data
both ways, and the 5 V draw is compared with the design review's ~300 mA estimate.

Tolerances (stated before running):
* Import: every component in the netlist is mapped to blocks or carries a flag with a reason.
* Channels: on all 8 channels, the far end decodes exactly what the MCU sent and the MCU
  decodes exactly what the far end sent (0 bit errors, 0 framing errors).
* Supply: average 5 V current with all 8 TX pairs terminated at the far end, over the traffic
  window, is within +/-20 % of 300 mA (240 to 360 mA). The idle figure is reported too.

Usage: python validation/m2_gate.py [--run-id ID] [--netlist PATH] [--bytes N]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time
from pathlib import Path

# before numpy loads (matplotlib imports it): see lesson "Threaded BLAS stalls small solves"
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from quirket.boards.rs422_revc import DEFAULT_NETLIST, make_board
from quirket.digital import bit_errors
from quirket.io.kicad import report_table

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "validation" / "runs" / "M2-board"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M2-board" / "Runs"
ESTIMATE_A = 0.300
TOL = 0.20


def commit():
    import subprocess

    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m2-gate")
    ap.add_argument("--netlist", default=str(DEFAULT_NETLIST))
    ap.add_argument("--bytes", type=int, default=4)
    a = ap.parse_args(argv)
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)

    board, rows, nl = make_board(a.netlist, n_bytes=a.bytes)
    unmapped = [r for r in rows if not r.blocks and not r.flag]
    baud = 115_200
    t_traffic0 = 20e-6
    stop = t_traffic0 + (a.bytes * 10 + 4) / baud * 1.03 + 20e-6
    t0 = time.time()
    r = board.run(stop, record="all")
    t_run = time.time() - t0

    mcu = r.block("U1")
    chans = []
    ok_ch = True
    for ch, u in enumerate(mcu.channels(), start=1):
        far = r.block(f"F{ch}RX")
        sent = board.data[ch]
        e_out, n_out = bit_errors(sent, bytes(far.received))
        e_in, n_in = bit_errors(sent, bytes(u.received))
        row = {"channel": ch, "kind": "USART" if ch <= 4 else "soft UART",
               "baud_actual": u.baud_actual, "baud_error": u.baud_error,
               "tx_bit_errors": e_out, "tx_bits": n_out, "rx_bit_errors": e_in, "rx_bits": n_in,
               "framing_errors": u.framing_errors + far.framing_errors}
        ok_ch &= e_out == 0 and e_in == 0 and row["framing_errors"] == 0
        chans.append(row)
    i_idle = r.supply_current("V5", 2e-6, t_traffic0 - 1e-6)
    t_end = max(max(t for t, _ in u.bits) for u in mcu.channels()) + 1 / baud
    i_traffic = r.supply_current("V5", t_traffic0, t_end)
    breakdown = r.supply_breakdown("+5V", t_traffic0, t_end)
    groups: dict[str, float] = {}
    for blk, i in breakdown.items():
        key = blk.split(".")[0]
        if key.startswith("R2"):
            key = "RX idle bias (R21-R28)"
        elif key.startswith("C"):
            key = "capacitors"
        groups[key] = groups.get(key, 0.0) + i
    groups = dict(sorted(groups.items(), key=lambda kv: -kv[1]))
    ok_supply = abs(i_traffic - ESTIMATE_A) <= TOL * ESTIMATE_A
    ok_map = not unmapped

    # plots ------------------------------------------------------------------------------------
    w = -r.i("V5")
    fig, ax = plt.subplots(2, 1, figsize=(9, 6))
    ax[0].plot(w.t * 1e6, w.y * 1e3, lw=0.6)
    ax[0].axhline(ESTIMATE_A * 1e3, color="k", ls="--", lw=0.8, label="design review ~300 mA")
    ax[0].axhline(i_traffic * 1e3, color="C1", lw=0.8, label=f"average {i_traffic * 1e3:.0f} mA")
    ax[0].set_xlabel("time (us)")
    ax[0].set_ylabel("5 V current (mA)")
    ax[0].legend(loc="lower right", fontsize=8)
    names = list(groups)
    ax[1].barh(names, [groups[n] * 1e3 for n in names])
    ax[1].invert_yaxis()
    ax[1].set_xlabel("average current from +5V during traffic (mA)")
    ax[1].tick_params(labelsize=7)
    fig.tight_layout()
    fig.savefig(out / "supply.png", dpi=110)
    plt.close(fig)
    fig, axs = plt.subplots(4, 2, figsize=(10, 8), sharex=True)
    for ch in range(1, 9):
        a_ = axs[(ch - 1) % 4][(ch - 1) // 4]
        v = r.v(f"RX{ch}_A") - r.v(f"RX{ch}_B")
        vt = r.v(f"TX{ch}_A") - r.v(f"TX{ch}_B")
        a_.plot(vt.t * 1e6, vt.y, lw=0.6, label="TX pair")
        a_.plot(v.t * 1e6, v.y, lw=0.6, label="RX pair")
        a_.set_title(f"channel {ch} ({chans[ch - 1]['kind']})", fontsize=8)
        a_.tick_params(labelsize=7)
    axs[0][0].legend(fontsize=7)
    fig.supxlabel("time (us)")
    fig.supylabel("differential (V)")
    fig.tight_layout()
    fig.savefig(out / "channels.png", dpi=110)
    plt.close(fig)

    res = {"commit": commit(), "netlist": str(Path(a.netlist).relative_to(ROOT)),
           "netlist_source": nl.comment, "run_s": t_run, "stats": r.stats,
           "mapping": [r_.__dict__ for r_ in rows], "unmapped": [r_.ref for r_ in unmapped],
           "channels": chans, "i_idle_A": i_idle, "i_traffic_A": i_traffic,
           "groups_A": groups, "breakdown_A": breakdown, "pass_map": ok_map,
           "pass_channels": bool(ok_ch), "pass_supply": bool(ok_supply)}
    res["pass"] = bool(ok_map and ok_ch and ok_supply)
    (out / "result.json").write_text(json.dumps(res, indent=1))
    (out / "mapping.md").write_text(report_table(rows) + "\n")
    write_note(out, a.run_id, res)


def write_note(out, run_id, res):
    lines = ["---", "milestone: M2-board", f"run_id: {run_id}", f"commit: {res['commit']}",
             f"result: {'pass' if res['pass'] else 'fail'}", "---",
             f"# Run {run_id}: does the rev C board import and draw about 300 mA?", "",
             "> Generated by `validation/m2_gate.py`. Do not type result numbers by hand.", "",
             ("- **Question:** Does every rev C part map to a block or a flag, do all 8 channels "
              "carry data both ways, and is the 5 V draw near the ~300 mA estimate?"),
             (f"- **Setup:** netlist `{res['netlist']}` ({res['netlist_source']}). Far-end "
              "fixture per channel: 10 m lossless cable to a 120 ohm + 1 k terminated AM26C32, "
              "and an AM26C31 driving back on a second cable, far side on its own supply."),
             "- **Reference:** design review estimate ~300 mA (number from the scope doc).",
             ("- **Tolerance (stated before the run):** all parts mapped or flagged; 0 bit and "
              "framing errors on all 8 channels both ways; traffic-window average within "
              "+/-20 % of 300 mA."),
             (f"- **Commit:** {res['commit']}; run time {res['run_s']:.1f} s, "
              f"{res['stats']['steps']} steps."), "",
             "## Result", "",
             (f"- Import: {len(res['mapping'])} components, unmapped without a flag: "
              f"{res['unmapped'] or 'none'}. Table: `mapping.md`."),
             f"- Channels: {'all pass' if res['pass_channels'] else 'FAIL'}.",
             (f"- 5 V current: idle {res['i_idle_A'] * 1e3:.1f} mA, traffic average "
              f"{res['i_traffic_A'] * 1e3:.1f} mA against ~300 mA: "
              f"{'pass' if res['pass_supply'] else 'FAIL'}. Plot `supply.png`."), "",
             "| channel | kind | baud error | TX bits wrong | RX bits wrong | framing errors |",
             "|---|---|---|---|---|---|"]
    for c in res["channels"]:
        lines.append(f"| {c['channel']} | {c['kind']} | {c['baud_error'] * 100:+.2f} % | "
                     f"{c['tx_bit_errors']}/{c['tx_bits']} | {c['rx_bit_errors']}/{c['rx_bits']} "
                     f"| {c['framing_errors']} |")
    lines += ["", "| part group | mA from +5V (traffic) |", "|---|---|"]
    for k, v in res["groups_A"].items():
        lines.append(f"| {k} | {v * 1e3:.2f} |")
    lines += ["", "## Verdict and next step", "",
              ("Gate passed on the RECONSTRUCTED netlist. Rerun on the real rev C export before "
               "treating the supply number as the board's." if res["pass"]
               else "Gate not passed; see FAIL lines.")]
    text = "\n".join(lines) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
