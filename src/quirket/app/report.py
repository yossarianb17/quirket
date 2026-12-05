"""A run's report: one self-contained HTML page made from its manifest (M7 stage F).

``write_report(run_dir)`` reads ``manifest.json`` and writes ``report.html`` beside it: what was
run (test, parameters, project, Quirket commit, when, how long), the summary as tables and the
charts as inline SVG. The page prints to PDF from a browser. Every number on it comes from the
manifest, so the report never disagrees with the run.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
from pathlib import Path

from quirket.app.store import read_json

COLOURS = ["#2a6fdb", "#1a9e63", "#c98a12", "#8a5cc9", "#d04848", "#2aa6a6", "#8c6a3f", "#666e7a"]


def esc(x) -> str:
    return html.escape(str(x))


def si(v, unit="") -> str:
    """1.2e-9 -> '1.2 n'."""
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return esc(v)
    if v == 0 or not math.isfinite(v):
        return f"{v:g} {unit}".strip()
    for m, p in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"), (1e-12, "p")):
        if abs(v) >= m * 0.9999:
            return f"{v / m:.4g} {p}{unit}".strip()
    return f"{v:.3e} {unit}".strip()


def table(head, rows) -> str:
    h = "".join(f"<th>{esc(x)}</th>" for x in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{h}</tr>{b}</table>"


def chart(series: dict, xlabel: str, ylabel: str, logx=False, logy=False, ylim=None) -> str:
    """Line chart as SVG. ``series``: name -> (xs, ys)."""
    W, H, L, R, T, B = 720, 300, 64, 16, 14, 42
    pts = [(x, y) for xs, ys in series.values() for x, y in zip(xs, ys)
           if math.isfinite(x) and math.isfinite(y) and (not logx or x > 0) and (not logy or y > 0)]
    if not pts:
        return ""
    fx = (lambda v: math.log10(v)) if logx else (lambda v: v)
    fy = (lambda v: math.log10(v)) if logy else (lambda v: v)
    x0, x1 = min(fx(p[0]) for p in pts), max(fx(p[0]) for p in pts)
    y0, y1 = ylim if ylim else (min(fy(p[1]) for p in pts), max(fy(p[1]) for p in pts))
    if not logy and not ylim:
        pad = (y1 - y0) * 0.08 or 1.0
        y0, y1 = y0 - pad, y1 + pad
    x1, y1 = (x1 if x1 > x0 else x0 + 1), (y1 if y1 > y0 else y0 + 1)

    def X(v):
        return L + (fx(v) - x0) / (x1 - x0) * (W - L - R)

    def Y(v):
        return T + (y1 - min(max(fy(v), y0), y1)) / (y1 - y0) * (H - T - B)

    g = []
    for k in range(5):
        yv = y0 + k * (y1 - y0) / 4
        xv = x0 + k * (x1 - x0) / 4
        yl = f"1e{yv:.0f}" if logy else f"{yv:.3g}"
        xl = si(10 ** xv) if logx else si(xv)
        yy = T + (y1 - yv) / (y1 - y0) * (H - T - B)
        xx = L + (xv - x0) / (x1 - x0) * (W - L - R)
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="#ddd"/>'
                 f'<text x="{L - 6}" y="{yy + 4:.1f}" text-anchor="end">{esc(yl)}</text>'
                 f'<text x="{xx:.1f}" y="{H - B + 16}" text-anchor="middle">{esc(xl)}</text>')
    leg = []
    for i, (name, (xs, ys)) in enumerate(series.items()):
        c = COLOURS[i % len(COLOURS)]
        d = " ".join(f"{'L' if j else 'M'}{X(x):.1f} {Y(y):.1f}" for j, (x, y) in
                     enumerate((x, y) for x, y in zip(xs, ys)
                               if math.isfinite(x) and math.isfinite(y) and (not logx or x > 0) and (not logy or y > 0) and (not ylim or fy(y) >= y0)))
        g.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="1.6"/>')
        leg.append(f'<span><i style="background:{c}"></i>{esc(name)}</span>')
    g.append(f'<text x="{(L + W - R) / 2}" y="{H - 6}" text-anchor="middle">{esc(xlabel)}</text>'
             f'<text x="14" y="{H / 2}" transform="rotate(-90 14 {H / 2})" text-anchor="middle">{esc(ylabel)}</text>')
    return (f'<div class="legend">{"".join(leg)}</div><svg viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
            + "".join(g) + "</svg>")


def _state_head(s: dict) -> str:
    if not s.get("bench"):
        return ""
    st = ", ".join(f"{esc(k)} {esc(v)}" for k, v in (s.get("state") or {}).items())
    out = (f"<p>Board state from test bench <b>{esc(s['bench'])}</b> at "
           f"{si(s.get('t_s', s.get('settle_s', 0)), 's')}{': ' + st if st else ''}.</p>")
    if s.get("changing"):
        out += (f"<p class='bad'>Still switching at this time: {esc(', '.join(s['changing']))}; "
                "the result uses a part-way state.</p>")
    return out


def _copper(m: dict) -> str:
    """Warnings about the board copper a result was computed on (zones the PCB file has not
    filled, nets it leaves in pieces), ahead of the result they qualify."""
    w = (m.get("summary") or {}).get("copper_warnings") or []
    if not w:
        return ""
    return ("<p class='bad'>The board copper this result used is incomplete:</p><ul>"
            + "".join(f"<li>{esc(x)}</li>" for x in w) + "</ul>")


def _data(m: dict) -> str:
    """Warnings about S-parameter data a result used outside its range (edge values held)."""
    w = (m.get("summary") or {}).get("data_warnings") or []
    if not w:
        return ""
    return ("<p class='bad'>S-parameter data was used outside its range:</p><ul>"
            + "".join(f"<li>{esc(x)}</li>" for x in w) + "</ul>")


def _cell(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    return f"{v:.6g}" if isinstance(v, float) else esc(v)


def _number(v, unit: str) -> str:
    if v is None:
        return "not a number"
    if unit in ("", "dB", "dBm", "%") or isinstance(v, (bool, str)):  # no k, M, m in front of these
        return f"{_cell(v)} {esc(unit)}".strip()
    return esc(si(v, unit))


def _results(s: dict) -> str:
    out = ""
    if "pass" in s:
        out += f"<p class='{'ok' if s['pass'] else 'bad'}'>{'Pass' if s['pass'] else 'Fail'}</p>"
    if s.get("bench"):
        out += f"<p>Test bench <b>{esc(s['bench'])}</b>.</p>"
    nan = float("nan")
    for it in s["results"]:
        k = it["kind"]
        if k == "number":
            out += f"<p>{esc(it['name'])}: <b>{_number(it['value'], it['unit'])}</b></p>"
        elif k == "check":
            out += (f"<p><span class='{'ok' if it['ok'] else 'bad'}'>{'Pass' if it['ok'] else 'FAIL'}</span> "
                    f"{esc(it['name'])}{': ' + esc(it['detail']) if it['detail'] else ''}</p>")
        elif k == "table":
            out += f"<h2>{esc(it['name'])}</h2>" + table(it["columns"], [[_cell(c) for c in r] for r in it["rows"]])
        elif k == "curve":
            ser = {n: ([nan if v is None else v for v in xs], [nan if v is None else v for v in ys])
                   for n, (xs, ys) in it["series"].items()}
            out += f"<h2>{esc(it['name'])}</h2>" + chart(ser, it["x"], it["y"], logx=it["logx"], logy=it["logy"])
        elif k == "note":
            out += f"<p>{esc(it['text'])}</p>"
    return out


def _summary(m: dict) -> str:
    s, t = m.get("summary") or {}, m.get("test")
    if m.get("status") != "done":
        return f"<p class='bad'>Status {esc(m.get('status'))}: {esc(m.get('error', ''))}</p>"
    if "results" in s:  # a test of the project's own: one display for all
        return _results(s)
    if len(s.get("states") or []) > 1:  # one result per board state marked in the bench's run
        return "".join(f"<h2>Board state at {si(x['t_s'], 's')}</h2>" + _summary(
            {**m, "summary": x}) for x in s["states"])
    if s.get("bench") and t in ("sparams", "verify_sparams", "ber"):
        return _state_head(s) + _summary({**m, "summary": {**s, "bench": None}})
    if t == "transient":
        out = f"<p>{s['steps']} steps to {si(s['stop_s'], 's')}, {s['nets']} signals saved in result.qres.</p>"
        if s.get("layout"):
            lc = s["layout"]
            out += (f"<p>Board copper in the circuit: {lc['nets']} signal nets as routed traces, "
                    f"{lc['power']} power nets as plane resistance, {lc['skipped']} nets left as "
                    "single nodes (layout.json).</p>")
        if s.get("sources"):
            out += "<h2>Sources</h2>" + table(["Source", "Average", "Peak"], [
                [esc(x["name"]), si(x["avg_a"], "A"), si(x["peak_a"], "A")] for x in s["sources"]])
        for key, title in (("uart_received", "UART bytes received"), ("uart_sent", "UART bytes sent")):
            if s.get(key):
                out += f"<h2>{title}</h2>" + table(["Block", "Bytes", "First bytes"], [
                    [esc(x["name"]), x["bytes"], f"<code>{esc(x['hex'])}</code>"] for x in s[key]])
        return out
    if t in ("sparams", "verify_sparams"):
        out = ""
        if s.get("held"):
            unk = [f"{k} at {sum(v)} of {len(v)} points" for k, v in s.get("unknown", {}).items() if any(v)]
            out += ("<p>Past their data, " + ", ".join(
                f"{esc(b)} (data {si(lo, 'Hz')} to {si(hi, 'Hz')})" for b, (lo, hi) in s["held"].items())
                + " were held at their edge values. "
                + (f"Results that depend on that: {esc('; '.join(unk))}." if unk else
                   "No result here depends on the held values.") + "</p>")
        if t == "verify_sparams":
            what = ", ".join(s.get("terms") or []) or "every Sij"
            where = (" in " + ", ".join(f"{si(lo, 'Hz')} to {si(hi, 'Hz')}" for lo, hi in s["bands"])
                     if s.get("bands") else "")
            out += (f"<p class='{'ok' if s['pass'] else 'bad'}'>{'Pass' if s['pass'] else 'Fail'}: {what} "
                    f"within {s['tol_db']} dB of {esc(s['reference'])}{where} (worst {s['worst_db']:.4f} dB).</p>")
            out += table(["Term", "Largest difference (dB)", ""], [
                [x["s"], f"{x['max_db']:.4f}", ("pass" if x["pass"] else "FAIL") if x.get("judged", True) else "not judged"]
                for x in s["rows"]])
        else:
            out += f"<p>Ports {esc(', '.join(s['ports']))}, z0 {s['z0']} Ω, {len(s['freqs'])} points.</p>"
        f = s["freqs"]
        out += chart({k: (f, v) for k, v in s["db"].items()}, "frequency (Hz)", "dB",
                     logx=f[-1] / f[0] > 20)
        return out
    if t in ("verify", "compare"):
        out = ""
        if t == "verify":
            out += (f"<p class='{'ok' if s['pass'] else 'bad'}'>{'Pass' if s['pass'] else 'Fail'} against "
                    f"{esc(s['reference'])}: each net within {s['tol_rel'] * 100:.3g} % of the reference "
                    f"peak-to-peak, time slide ±{si(s['slide_s'], 's')} (tube error).</p>")
            out += table(["Net", "Reference p-p", "Tube error", "% of p-p", ""], [
                [esc(x["net"]), si(x["pp_V"], "V"), si(x["tube_err_V"], "V"), f"{x['tube_err_rel'] * 100:.4f}",
                 "pass" if x["pass"] else "FAIL"] for x in s["nets"]])
        else:
            out += f"<p>Run A {esc(s['run_a'])}, run B {esc(s['run_b'])}.</p>"
            out += table(["Net", "Largest difference", f"With ±{si(s['slide_s'], 's')} slide"], [
                [esc(x["net"]), si(x["max_abs_V"], "V"), si(x["tube_err_V"], "V")] for x in s["nets"]])
        ch = s.get("chart")
        if ch:
            out += f"<h2>{esc(ch['net'])}</h2>" + chart(
                {k: ([p[0] for p in v], [p[1] for p in v]) for k, v in ch["series"].items()}, "time (s)", "V")
        return out
    if t == "layout_effect":
        out = (f"<p>{esc(s['layout'])}: {len(s['modelled'])} nets with routed traces"
               + (f", power {esc(', '.join(s['power_nets']))} as plane resistance" if s["power_nets"] else "")
               + f"; {len(s['skipped'])} nets left as single nodes. Ideal wires {s['seconds_off']:.0f} s "
               f"({s['steps_off']} steps), board copper {s['seconds_on']:.0f} s ({s['steps_on']} steps).</p>")
        if s["pins"]:
            out += "<h2>Signal pins</h2>" + table(
                ["Pin", "Net", "Largest difference", "After the trace delay", "Slide", "Net p-p"], [
                    [esc(x["pin"]), esc(x["net"]), si(x["max_dV"], "V"), si(x["tube_dV"], "V"),
                     si(x["slide_s"], "s"), si(x["pp_V"], "V")] for x in s["pins"]])
        if s["power"]:
            out += "<h2>Supply at the power pins</h2>" + table(
                ["Pin", "Net", "Copper resistance", "Lowest", "Average", "Largest drop"], [
                    [esc(x["pin"]), esc(x["net"]), (si(x["R_ohm"], "Ω") if x["R_ohm"] is not None else "not joined in copper"), f"{x['min_V']:.5f} V",
                     f"{x['mean_V']:.5f} V", "–" if x["drop_max_V"] is None else si(x["drop_max_V"], "V")]
                    for x in s["power"]])
        if s.get("skipped"):
            out += "<h2>Nets left as single nodes</h2>" + table(["Net", "Why"], [
                [esc(k), esc(v)] for k, v in sorted(s["skipped"].items())])
        ch = s.get("chart")
        if ch:
            out += f"<h2>{esc(ch['net'])}</h2>" + chart(
                {k: ([p[0] for p in v], [p[1] for p in v]) for k, v in ch["series"].items()}, "time (s)", "V")
        return out
    if t == "ber":
        out = (f"<p>{s['modulation'].upper()} from {esc(s['ports'][0])} to {esc(s['ports'][1])}, band "
               f"{si(s['band'][0], 'Hz')} to {si(s['band'][1], 'Hz')}, receiver noise figure {s['nf_db']:g} dB. "
               f"Eb/N0 to reach BER {s['target']:g}; the ideal channel needs {s['ideal_ebn0_db']:.2f} dB.</p>")
        out += table(["Rate", "Carrier", "fc", "|S21|", "EVM (no noise)", "Eb/N0", "ISI loss", "NF loss", "Total loss", ""], [
            [si(r["rate"], "sym/s"), esc(r["position"]), si(r["fc"], "Hz"), f"{r['gain_db']:.2f} dB",
             f"{r['evm_db']:.1f} dB", f"{r['ebn0_db']:.2f} dB", f"{r['isi_loss_db'] + 0:.2f} dB",
             f"{r['nf_loss_db'] + 0:.2f} dB", f"{r['total_loss_db'] + 0:.2f} dB",
             "outside the data" if r["unknown_data"] else ""] for r in s["rows"]])
        e = s["ebn0_db"]
        out += chart({k: (e, v) for k, v in s["ber"].items()}, "Eb/N0 (dB)", "BER", logy=True, ylim=(-12, 0))
        return out
    return f"<pre>{esc(json.dumps(s, indent=1))[:20000]}</pre>"


CSS = """body{font:14px/1.45 system-ui,sans-serif;color:#1d2024;max-width:900px;margin:24px auto;padding:0 16px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:22px 0 6px}
table{border-collapse:collapse;margin:6px 0}th,td{border-bottom:1px solid #ddd;padding:4px 8px;text-align:left;
vertical-align:top}th{color:#666;font-weight:500}code{font:12px ui-monospace,monospace}
.meta td:first-child{color:#666}.ok{color:#1a7f4f;font-weight:600}.bad{color:#c03535;font-weight:600}
svg text{font-size:11px;fill:#555}.legend{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;margin:8px 0}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px}
footer{margin-top:28px;color:#888;font-size:12px}"""


def make_report(m: dict) -> str:
    started = m.get("started", "")
    params = m.get("params") or {}
    meta = table(["", ""], [
        ["Test", esc(m.get("title", m.get("test")))], ["Run", f"<code>{esc(m.get('id'))}</code>"],
        ["Project", f"<code>{esc(m.get('project'))}</code>"], ["Quirket", f"<code>{esc(m.get('quirket'))}</code>"],
        ["Started", esc(started)], ["Took", f"{m.get('seconds', '–')} s"], ["Status", esc(m.get("status"))]])
    meta = meta.replace("<table>", "<table class='meta'>", 1)
    ptab = table(["Parameter", "Value"], [[esc(k), esc(v) or "<i>default</i>"] for k, v in params.items()]) \
        if params else "<p>Defaults.</p>"
    made = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{esc(m.get('title'))} · "
            f"{esc(m.get('id'))}</title><style>{CSS}</style></head><body>"
            f"<h1>{esc(m.get('title'))}</h1>{meta}<h2>Parameters</h2>{ptab}<h2>Result</h2>{_copper(m)}{_data(m)}{_summary(m)}"
            f"<footer>Made by Quirket from runs/{esc(m.get('id'))}/manifest.json on {esc(made)}. "
            f"Files: {esc(', '.join(m.get('files') or []))}.</footer></body></html>")


def write_report(run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    m = read_json(run_dir / "manifest.json")
    out = run_dir / "report.html"
    out.write_text(make_report(m), encoding="utf-8")
    return out
