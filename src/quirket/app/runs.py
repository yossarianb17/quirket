"""Tests the app can run, and the run library (M7 stage D).

A run lives in ``<project>/runs/<id>/``: ``manifest.json`` (what was run, on which project
and Quirket commit, when, how long, its status and a summary) plus what the test made
(``result.qres`` for a transient, ``sparams.sNp`` for S-parameters). The app lists runs by
reading the manifests, so a run started anywhere else that writes one shows up too.

Tests:

- ``transient``: runs the project as ``quirket run`` does (``[run] stop``, or a stop given in
  the app) and saves the result. Summary: steps, every source's average and peak current,
  bytes each UART sender sent and each receiver got.
- ``sparams``: S-parameters between two or more nets of the built circuit (each port
  terminated in z0), over a log or linear sweep; saved as Touchstone.
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import numpy as np

BENCH_PARAM = {"label": "Test bench", "default": "", "choices": "benches"}
"""Every test that runs the board takes one: a [bench.NAME] of quirket.toml (blank: [run] bench,
else none). The app fills the choices from the project's benches."""

COPPER_PARAM = {"label": "Board copper", "default": "project",
                "choices": {"project": "As quirket.toml says", "off": "Off (ideal wires)",
                            "traces": "Signal traces", "traces+power": "Signal traces and power planes"}}
OUTSIDE_PARAM = {"label": "Outside a part's S-parameter data", "default": "flag",
                 "choices": {"flag": "Hold its edge value; flag results that depend on it",
                             "error": "Stop with an error"}}
AT_PARAM = {"label": "Board states at (s in the bench's run, comma separated; blank: after settle)",
            "default": ""}
"""Frequency-domain tests: times marked in the bench's transient; one result per board state."""

TESTS = {
    "transient": {"title": "Transient run",
                  "doc": "Run the project in time (digital, analog and RF on one timeline) and "
                         "save every signal. Reports supply currents and UART bytes. Board "
                         "copper puts the routed traces (and power planes) of the PCB into the "
                         "circuit; the board view then shows signals along the routes.",
                  "params": {"bench": BENCH_PARAM,
                             "stop": {"label": "Stop time (s)", "default": "auto"},
                             "layout": {"label": "Board copper", "default": "project",
                                        "choices": {"project": "As quirket.toml says",
                                                    "off": "Off (ideal wires)",
                                                    "traces": "Signal traces",
                                                    "traces+power": "Signal traces and power planes"}}}},
    "layout_effect": {"title": "Board copper effect",
                      "doc": "Run the board twice, with ideal wires and with its routed copper "
                             "(traces, and power planes if chosen), and report what the copper "
                             "changes: at every pin of a modelled net the largest difference and "
                             "the difference left after allowing the trace delay, and the supply "
                             "drop at each power pin. Single-board projects with a PCB file.",
                      "params": {"bench": BENCH_PARAM,
                                 "layout": {"label": "Board copper", "default": "traces+power",
                                            "choices": {"traces": "Signal traces",
                                                        "traces+power": "Signal traces and power planes"}},
                                 "stop": {"label": "Stop time (s)", "default": "auto"}}},
    "sparams": {"title": "S-parameters",
                "doc": "Small-signal S-parameters between nets you pick, each terminated in "
                       "z0 (needs analog or RF blocks between them). Conditions set nets (a "
                       "connector's control pins, say) before: the board settles and its "
                       "switches take their state.",
                "params": {"bench": BENCH_PARAM, "at": AT_PARAM, "layout": COPPER_PARAM,
                           "outside": OUTSIDE_PARAM,
                           "ports": {"label": "Port nets, comma separated", "default": ""},
                           "f_start": {"label": "Start (Hz; blank: data range)", "default": ""},
                           "f_stop": {"label": "Stop (Hz; blank: data range)", "default": ""},
                           "points": {"label": "Points", "default": "201"},
                           "z0": {"label": "z0 (ohm)", "default": "50"}}},
    "verify": {"title": "Verify against a reference",
               "doc": "Run the project and compare nets with a reference: ngspice on the same "
                      "netlist, or a CSV file (time column, then one column per net, e.g. a "
                      "measurement). Pass when every net is within the tolerance.",
               "params": {"bench": BENCH_PARAM,
                          "nets": {"label": "Nets, comma separated", "default": ""},
                          "reference": {"label": "Reference: ngspice or a .csv path", "default": "ngspice"},
                          "tol_pct": {"label": "Tolerance (% of reference p-p)", "default": "1"},
                          "slide_ps": {"label": "Time slide (ps)", "default": "50"},
                          "maxstep_ns": {"label": "ngspice max step (ns)", "default": "1"}}},
    "verify_sparams": {"title": "Verify S-parameters",
                       "doc": "Compare the S-parameters between nets with a Touchstone file "
                              "(a measurement or a vendor model), at the file's frequencies.",
                       "params": {"bench": BENCH_PARAM, "at": AT_PARAM, "layout": COPPER_PARAM,
                           "outside": OUTSIDE_PARAM,
                           "ports": {"label": "Port nets, comma separated", "default": ""},
                                  "reference": {"label": "Reference .sNp path", "default": ""},
                                  "tol_db": {"label": "Tolerance (dB; floor -100 dB)", "default": "0.5"},
                                  "terms": {"label": "Terms judged (e.g. S21, S12; blank: every Sij)", "default": ""},
                                  "bands": {"label": "Bands (Hz, lo-hi, comma separated; blank: the whole file)", "default": ""}}},
    "ber": {"title": "Bit error rate (comms)",
            "doc": "BPSK or QPSK through the path between two nets (its S21 from the circuit), "
                   "with root-raised-cosine shaping and a receiver noise figure: Eb/N0 to reach "
                   "the target BER at the band's edges and centre, split into filtering (ISI) "
                   "and noise-figure loss.",
            "params": {"bench": BENCH_PARAM, "at": AT_PARAM, "layout": COPPER_PARAM,
                           "outside": OUTSIDE_PARAM,
                           "ports": {"label": "Input net, output net", "default": ""},
                       "band": {"label": "Band (Hz, low, high; blank: data range)", "default": ""},
                       "rates": {"label": "Symbol rates (sym/s, comma separated)", "default": "1e6, 10e6"},
                       "modulation": {"label": "Modulation (qpsk or bpsk)", "default": "qpsk"},
                       "nf_db": {"label": "Noise figure of the receiving chain (dB)", "default": "0"},
                       "target": {"label": "Target BER", "default": "1e-6"}}},
    "compare": {"title": "Compare two runs",
                "doc": "Overlay the same nets from two saved transient runs and report the "
                       "largest difference (for example before and after a model change).",
                "params": {"run_a": {"label": "Run A (id)", "default": ""},
                           "run_b": {"label": "Run B (id)", "default": ""},
                           "nets": {"label": "Nets, comma separated", "default": ""},
                           "slide_ps": {"label": "Time slide (ps)", "default": "50"}}},
}


def quirket_commit() -> str:
    root = Path(__file__).resolve().parents[3]
    try:
        out = subprocess.run(["git", "rev-parse", "--short=10", "HEAD"], cwd=root,
                             capture_output=True, text=True, check=False, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        out = ""
    if out:
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no", "src"], cwd=root,
                               capture_output=True, text=True, check=False, timeout=5).stdout.strip()
        return out + ("+dirty" if dirty else "")
    if not out:
        from importlib.metadata import PackageNotFoundError, version

        try:
            return "quirket " + version("quirket")
        except PackageNotFoundError:
            return "unknown"
    return out


def _num(v, name, cast=float):
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: expected a number, got {v!r}") from None


def _load(project_path: Path, params: dict):
    """The project, set to build with the test's bench."""
    from quirket import project as qp

    if str(params.get("conditions") or "").strip():
        raise ValueError("conditions moved to test benches: add a [bench.NAME] with a drive "
                         "table to quirket.toml and pick it in the test")
    pr = qp.load(project_path)
    pr.bench_name = str(params.get("bench") or "").strip() or None
    return pr


def _set_layout(pr, choice):
    """Board copper for this run: "project" leaves quirket.toml's [layout] as it is."""
    choice = str(choice or "project").strip()
    if choice == "project":
        return
    if choice not in ("off", "traces", "traces+power"):
        raise ValueError(f"layout: {choice!r}; choose project, off, traces or traces+power")
    if not hasattr(pr, "layout_override"):
        raise ValueError("Board copper works on a single-board project with a PCB file; this is a "
                         "system of boards (set [layout] in each board's own project instead)")
    if choice == "off":
        pr.layout_override = {}
        return
    if pr.file("pcb") is None:
        raise ValueError("Board copper needs the board's PCB file ([board] pcb = ...)")
    base = {k: v for k, v in (pr.config.get("layout") or {}).items() if k not in ("nets", "power", "enabled")}
    pr.layout_override = {**base, "nets": "all", "power": "all" if choice == "traces+power" else []}


def layout_json(pr) -> dict | None:
    """What the layout step put in the circuit, for the board view (signals along routes, plane
    drop) and the run summary. None when the run had no board copper."""
    rep = getattr(pr, "layout", None)
    if rep is None:
        return None
    if hasattr(rep, "to_dict"):  # M5 stage D: sections with their segment geometry
        return rep.to_dict()
    from quirket.layout.netlist import TraceNetwork

    nets = {}
    for q, m in rep.models.items():
        tn = TraceNetwork("x", m)
        nets[q] = {"pins": {f"{r}.{p}": n for (r, p), n in m.pin_nodes.items()},
                   "sections": [{"a": s.a, "b": s.b, "length_mm": s.length, "r": s.r, "l": s.l,
                                 "c": s.c, "z0": s.z0 if s.c > 0 else None, "td": s.td,
                                 "layers": list(s.layers), "cells": tn.cells(s),
                                 "nodes": [s.a, *(f"{q}~s{k}.{i}" for i in range(1, tn.cells(s))), s.b]}
                                for k, s in enumerate(m.sections)],
                   "notes": list(m.notes)}
    power = {q: {"pins": {f"{r}.{p}": n for (r, p), n in pm.pin_nodes.items()},
                 "resistors": [[a, b, r] for a, b, r in pm.resistors], "cells": pm.cells,
                 "notes": list(pm.notes)} for q, pm in rep.power.items()}
    return {"nets": nets, "power": power, "skipped": dict(rep.skipped)}


def _layout_counts(lay):
    if not lay:
        return None
    return {"nets": len(lay.get("nets", {})), "power": len(lay.get("power", {})),
            "skipped": len(lay.get("skipped", {}))}


def run_transient(project_path: Path, out: Path, params: dict) -> dict:

    pr = _load(project_path, params)
    stop = params.get("stop", "auto")
    if stop not in ("", "auto", None):
        pr.config = {**pr.config, "run": {**pr.config.get("run", {}), "stop": _num(stop, "stop")}}
    _set_layout(pr, params.get("layout"))
    circuit, r = pr.run(save_to=out / "result.qres")
    lay = layout_json(pr)
    files = ["result.qres"]
    if lay is not None:
        (out / "layout.json").write_text(json.dumps(lay))
        files.append("layout.json")
    sources = []
    for name, blk in circuit.blocks.items():
        if type(blk).__name__ == "VSource" and f"#i:{name}" in r._col:
            i = -r.i(name).y  # current out of the + terminal
            sources.append({"name": name, "avg_a": float(r.supply_current(name)),
                            "peak_a": float(np.max(np.abs(i))) if len(i) else 0.0})
    sent, got = [], []
    for name, blk in circuit.blocks.items():
        data = getattr(blk, "_params", {}).get("data")
        if isinstance(data, (bytes, bytearray)) and hasattr(blk, "process"):
            sent.append({"name": name, "bytes": len(data), "hex": bytes(data[:32]).hex(" ")})
        rx = getattr(blk, "received", None)
        if isinstance(rx, (bytes, bytearray)):
            got.append({"name": name, "bytes": len(rx), "hex": bytes(rx[:32]).hex(" ")})
        if hasattr(blk, "channels"):
            for k, ch in enumerate(blk.channels()):
                rx = getattr(ch, "received", None)
                if isinstance(rx, (bytes, bytearray)):
                    got.append({"name": f"{name} UART{k}", "bytes": len(rx), "hex": bytes(rx[:32]).hex(" ")})
    return {"files": files, "summary": {
        "bench": pr.bench.name if getattr(pr, "bench", None) else None,
        "stop_s": r.stop, "steps": int(r.stats["steps"]), "nets": len(r._col),
        "sources": sources, "uart_sent": sent, "uart_received": got,
        "layout": _layout_counts(lay)}}


def run_layout_effect(project_path: Path, out: Path, params: dict) -> dict:
    """The project with ideal wires and with its board copper; what the copper changes."""
    from quirket.compare import tube_error

    choice = str(params.get("layout") or "traces+power")
    if choice not in ("traces", "traces+power"):
        raise ValueError("layout: choose traces or traces+power")
    stop = params.get("stop", "auto")
    runs = {}
    for tag, how, name in (("off", "off", "layout_off.qres"), ("on", choice, "result.qres")):
        pr = _load(project_path, params)
        if stop not in ("", "auto", None):
            pr.config = {**pr.config, "run": {**pr.config.get("run", {}), "stop": _num(stop, "stop")}}
        _set_layout(pr, how)
        t0 = time.time()
        _c, r = pr.run(save_to=out / name)
        runs[tag] = (pr, r, time.time() - t0)
    pr_on, r_on, s_on = runs["on"]
    _pr_off, r_off, s_off = runs["off"]
    lay = layout_json(pr_on) or {"nets": {}, "power": {}, "skipped": {}}
    (out / "layout.json").write_text(json.dumps(lay))
    pins = []
    for q, m in pr_on.layout.models.items():
        if q not in r_off._col:
            continue
        b = r_off.v(q)
        slide = max(sum(s.td for s in m.sections), 50e-12)  # at most the whole net's delay
        for (ref, pin), node in sorted(m.pin_nodes.items()):
            if node not in r_on._col:
                continue
            a = r_on.v(node)
            t = np.union1d(a.t, b.t)
            pins.append({"pin": f"{ref}.{pin}", "net": q, "node": node,
                         "max_dV": float(np.max(np.abs(a.at(t) - b.at(t)))),
                         "tube_dV": float(tube_error(a, b, slide)), "slide_s": slide,
                         "pp_V": float(b.max - b.min)})
    pins.sort(key=lambda x: -x["max_dV"])
    power = []
    for q, pm in pr_on.layout.power.items():
        nom = r_off.v(q) if q in r_off._col else None
        for (ref, pin), node in sorted(pm.pin_nodes.items()):
            if node == q or node not in r_on._col:
                continue
            w = r_on.v(node)
            power.append({"pin": f"{ref}.{pin}", "net": q, "node": node, "R_ohm": pm.resistance(q, node),
                          "min_V": float(w.y.min()), "mean_V": float(w.y.mean()),
                          "drop_max_V": float(np.max(nom.at(w.t) - w.y)) if nom is not None else None})
    power.sort(key=lambda x: -(x["drop_max_V"] or 0))
    chart = None
    if pins:
        w = pins[0]
        chart = {"net": f"{w['pin']} ({w['net']})",
                 "series": {"ideal wires": _trace(r_off.v(w["net"])), "board copper": _trace(r_on.v(w["node"]))}}
    return {"files": ["result.qres", "layout_off.qres", "layout.json"], "summary": {
        "layout": choice, "modelled": sorted(lay["nets"]), "power_nets": sorted(lay["power"]),
        "skipped": lay["skipped"], "pins": pins, "power": power, "chart": chart,
        "seconds_off": s_off, "seconds_on": s_on,
        "steps_off": int(r_off.stats["steps"]), "steps_on": int(r_on.stats["steps"])}}


def _port_nodes(pr, c, nets):
    """The circuit node for each port net. A net whose copper is modelled ([layout]) has a node
    per pin; the port goes on the connector's pin (a J / P / X / CN part), else on the node
    that keeps the bare net name; a name like ``NET@REF.PIN`` picks a pin's node itself."""
    import re

    layout = getattr(pr, "layout", None)
    out = []
    for net in nets:
        m = layout.models.get(net) if layout is not None else None
        if m is None:
            out.append(net)
            continue
        conn = [node for (ref, _p), node in sorted(m.pin_nodes.items())
                if re.match(r"(J|P|X|CN)\d", ref)]
        out.append(conn[0] if len(conn) == 1 else net)
    return out


def _same(a, b) -> bool:
    try:
        return bool(np.allclose(np.asarray(a, float), np.asarray(b, float), rtol=1e-6, atol=1e-9))
    except (TypeError, ValueError):
        return a == b


def _bench_states(project_path: Path, params: dict):
    """The circuit for a frequency-domain test and the board states to analyse it in.

    With a test bench, the board runs in time under the bench's drives once. Each time marked
    in ``at`` (seconds, comma separated; blank: the bench's ``settle``) gives one state: every
    block whose RF behaviour follows its controls (an SPnT switch, an amplifier on a supply)
    takes the state it has then. A block whose state differs a moment earlier (``changing``)
    was still switching at that time. With no bench: one state, the circuit as built,
    switches in their power-on state (all throws off)."""
    from quirket.rf.envelope import Probe, _stateful

    pr = _load(project_path, params)
    _set_layout(pr, params.get("layout"))
    c = pr.build()
    c.project_root = Path(project_path).parent if Path(project_path).suffix else Path(project_path)
    c.port_nodes = lambda nets: _port_nodes(pr, c, nets)
    c.copper_nets = set(pr.layout.models) if getattr(pr, "layout", None) is not None else set()
    bench = getattr(pr, "bench", None)
    at = [_num(x, "at") for x in str(params.get("at") or "").replace(",", " ").split()]
    if bench is None:
        if at:
            raise ValueError("at: marked times are times in a test bench's run; pick a bench")
        return c, [{}]
    if any(t < 0 for t in at):
        raise ValueError("at: times must be 0 s or later")
    times = at or [bench.settle]
    res = c.run(max(max(times), 1e-12))
    blocks = _stateful(c)
    states = []
    for t in times:
        now, before = Probe(res, t), Probe(res, t - min(0.01 * t, 20e-9))
        st = {b.name: b.rf_update(t, now) for b in blocks}
        changing = sorted(b.name for b in blocks if not _same(b.rf_update(t - min(0.01 * t, 20e-9), before), st[b.name]))
        states.append({"_raw": st, "bench": bench.name, "t_s": t, "settle_s": t,
                       "state": {k: str(v) for k, v in st.items()}, "changing": changing})
    return c, states


def _over_states(core):
    """A frequency-domain test run once per board state of :func:`_bench_states`; with more
    than one state, the summary lists each (``states``) and leads with the first."""
    from quirket.rf.envelope import _stateful

    def run(project_path: Path, out: Path, params: dict) -> dict:
        c, states = _bench_states(project_path, params)
        results = []
        for k, st in enumerate(states):
            raw = st.pop("_raw", {})
            for b in _stateful(c):
                if b.name in raw:
                    b.rf_initial = raw[b.name]  # the next build keeps it
            tag = f"_t{k + 1}" if len(states) > 1 else ""
            results.append(core(c, st, out, params, tag))
        if len(results) == 1:
            return results[0]
        return {"files": [f for r in results for f in r["files"]],
                "summary": {**results[0]["summary"], "at": [st["t_s"] for st in states],
                            "states": [r["summary"] for r in results]}}

    run.__doc__ = core.__doc__
    return run


def _sparams(c, cond, out: Path, params: dict, tag: str) -> dict:
    from quirket.rf import touchstone

    ports = [p.strip() for p in str(params.get("ports", "")).split(",") if p.strip()]
    if len(ports) < 1:
        raise ValueError("ports: give at least one net (two for S21)")
    # blank limits: where every S-parameter file in the circuit has data, else 1 MHz to 6 GHz
    lo, hi = 1e6, 6e9
    nets = [b.network for b in c.blocks.values() if getattr(b, "network", None) is not None]
    if nets:
        lo, hi = max(float(x.f[0]) for x in nets), min(float(x.f[-1]) for x in nets)
    f0 = _num(params.get("f_start") or lo, "f_start")
    f1 = _num(params.get("f_stop") or hi, "f_stop")
    n = _num(params.get("points") or 201, "points", int)
    z0 = _num(params.get("z0") or 50, "z0")
    if not (0 < f0 < f1) or n < 2:
        raise ValueError(f"sweep: need 0 < start < stop and at least 2 points (got {f0:g} to {f1:g} Hz)")
    nodes = c.port_nodes(ports)
    known = set()
    for b in c.blocks.values():
        known.update(b._nets.values())
    bad = [p for p, q in zip(ports, nodes, strict=True) if q == p and p not in known | c.copper_nets]
    if bad:
        raise ValueError(f"no net {bad[0]!r} in the circuit")
    freqs = np.geomspace(f0, f1, n) if f1 / f0 > 20 else np.linspace(f0, f1, n)
    held = _hold_outside(c, freqs, params)
    net = c.sparams(freqs, nodes, z0=z0, unknown_tol_db=UNKNOWN_TOL_DB if held else None)
    name = f"sparams{tag}.s{len(ports)}p"
    touchstone.write(net, out / name, comments=f"Quirket S-parameters, ports {', '.join(ports)}"
                     + (f", board state at {cond['t_s']:g} s" if "t_s" in cond else ""))
    s = np.asarray(net.s)
    curves = {f"S{i + 1}{j + 1}": [float(x) for x in 20 * np.log10(np.maximum(np.abs(s[:, i, j]), 1e-15))]
              for i in range(len(ports)) for j in range(len(ports))}
    return {"files": [name], "summary": {**cond, "ports": ports, "z0": z0, "freqs": [float(f) for f in freqs],
                                         "db": curves, **_unknown_summary(net, held, len(ports))}}


UNKNOWN_TOL_DB = 0.5
"""A result point depends on held data when replacing the held part's S by an open, short,
match or thru moves it by more than this (``quirket.rf.envelope._unknown``)."""


def _hold_outside(c, freqs, params) -> dict:
    """Policy for frequencies outside a part's S-parameter data (the test's ``outside``):
    "flag" holds each such part's edge values there and returns {part: [lo, hi]} of its data;
    "error" leaves the parts as they are, so the analysis stops at the first one."""
    how = str(params.get("outside") or "flag").strip()
    if how not in ("flag", "error"):
        raise ValueError("outside: flag or error")
    held = {}
    if how == "error":
        return held
    lo, hi = float(np.min(freqs)), float(np.max(freqs))
    for b in c.blocks.values():
        net = getattr(b, "network", None)
        if net is None or not hasattr(net, "extended"):
            continue
        dlo, dhi = net.data_range
        if lo < dlo or hi > dhi:
            b.network = net.extended(lo, hi)
            held[b.name] = [float(dlo), float(dhi)]
    return held


def _unknown_summary(net, held: dict, n: int) -> dict:
    """{"held": {part: data range}, "unknown": {Sij: [bool per frequency]}} when parts were held."""
    if not held:
        return {}
    mask = getattr(net, "unknown", None)
    unk = {f"S{i + 1}{j + 1}": [bool(x) for x in (mask[:, i, j] if mask is not None else
                                                     np.zeros(len(net.f), bool))]
           for i in range(n) for j in range(n)}
    return {"held": held, "unknown": unk}


def _data_range(c, lo=1e6, hi=6e9):
    """Where every S-parameter file in the circuit has data (else ``lo``..``hi``)."""
    nets = [b.network for b in c.blocks.values() if getattr(b, "network", None) is not None]
    if nets:
        lo, hi = max(float(x.f[0]) for x in nets), min(float(x.f[-1]) for x in nets)
    return lo, hi


def _ber(c, cond, out: Path, params: dict, tag: str) -> dict:
    """``quirket.comms.ber_table`` on the path between two nets of the built circuit."""
    from quirket.comms import Band, ber_table, ideal_ebn0

    ports = _nets(params, "ports")
    if len(ports) != 2:
        raise ValueError("ports: give the input net and the output net")
    known = {n for b in c.blocks.values() for n in b._nets.values()}
    nodes = c.port_nodes(ports)
    bad = [p for p, q in zip(ports, nodes, strict=True) if q == p and p not in known | c.copper_nets]
    if bad:
        raise ValueError(f"no net {bad[0]!r} in the circuit")
    band = [x for x in str(params.get("band", "")).replace(",", " ").split() if x]
    lo, hi = _data_range(c) if not band else (_num(band[0], "band"), _num(band[-1], "band"))
    if len(band) not in (0, 2) or not 0 < lo < hi:
        raise ValueError("band: give the low and high edge in Hz, or leave it blank")
    rates = [_num(x, "rates") for x in str(params.get("rates", "")).replace(",", " ").split()]
    if not rates or min(rates) <= 0:
        raise ValueError("rates: give one or more symbol rates (sym/s)")
    mod = str(params.get("modulation") or "qpsk").strip().lower()
    if mod not in ("qpsk", "bpsk"):
        raise ValueError("modulation: qpsk or bpsk")
    nf = _num(params.get("nf_db") or 0, "nf_db")
    target = _num(params.get("target") or 1e-6, "target")
    if not 0 < target < 0.5:
        raise ValueError("target: a BER between 0 and 0.5")
    # the channel grid reaches past the band edges; S-parameter files are held flat there and
    # any row that depends on the held part is marked (M6 E8: unknown_tol_db)
    margin = max(1.5 * 1.35 * max(rates), 20e6) * 1.01
    if str(params.get("outside") or "flag").strip() not in ("flag", "error"):
        raise ValueError("outside: flag or error")
    for b in c.blocks.values():
        if getattr(b, "network", None) is not None and params.get("outside") != "error":
            b.network = b.network.extended(max(b.network.f[0] - margin - (hi - lo), 1.0), b.network.f[-1] + margin + (hi - lo))
    rows = ber_table({"path": Band(lo, hi, lambda f: c.sparams(f, nodes, unknown_tol_db=0.5), nf)}, rates,
                     modulation=mod, target=target, curves=True)
    if not rows:
        raise ValueError(f"no symbol rate fits in the band ({lo:g} to {hi:g} Hz) with roll-off 0.35")
    keep = ("rate", "position", "fc", "nf_db", "gain_db", "evm_db", "ebn0_db", "isi_loss_db",
            "nf_loss_db", "total_loss_db", "delay_s", "unknown_data")
    table = [{k: (float(r[k]) if k not in ("position", "unknown_data") else r[k]) for k in keep} for r in rows]
    curves = {f"{r['rate'] / 1e6:g} Msym/s {r['position']}": [float(x) for x in r["ber"]] for r in rows}
    (out / f"ber{tag}.json").write_text(json.dumps({"rows": table, "ebn0_db": [float(x) for x in rows[0]["ebn0"]],
                                              "ber": curves}, indent=1))
    from quirket.comms import ber_theory

    e = [float(x) for x in rows[0]["ebn0"]]
    return {"files": [f"ber{tag}.json"], "summary": {**cond,
        "ports": ports, "band": [lo, hi], "modulation": mod, "target": target, "nf_db": nf,
        "ideal_ebn0_db": ideal_ebn0(target, mod), "rows": table, "ebn0_db": e,
        "ber": {"ideal": [float(x) for x in ber_theory(np.asarray(e), mod)], **curves}}}


def _nets(params, key="nets"):
    nets = [n.strip() for n in str(params.get(key, "")).split(",") if n.strip()]
    if not nets:
        raise ValueError(f"{key}: give at least one net")
    return nets


def _trace(w, n=1500):
    """A short copy of a waveform for the page's chart (min/max per bucket keeps the edges)."""
    t, y = np.asarray(w.t), np.asarray(w.y)
    if len(t) <= 2 * n:
        return [[float(a), float(b)] for a, b in zip(t, y)]
    edges = np.linspace(t[0], t[-1], n + 1)
    idx = np.searchsorted(t, edges)
    out = []
    for i in range(n):
        lo, hi = idx[i], max(idx[i + 1], idx[i] + 1)
        seg = y[lo:hi]
        k1, k2 = lo + int(np.argmin(seg)), lo + int(np.argmax(seg))
        for k in sorted({k1, k2}):
            out.append([float(t[k]), float(y[k])])
    return out


def read_csv_reference(path: Path) -> dict:
    """``time, net1, net2, ...`` with a header row (comma or whitespace separated)."""
    from quirket.core.waveform import Waveform

    lines = [ln for ln in path.read_text().splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    sep = "," if "," in lines[0] else None
    head = [h.strip() for h in lines[0].split(sep)]
    data = np.array([[float(x) for x in ln.split(sep)] for ln in lines[1:]])
    if data.ndim != 2 or data.shape[1] != len(head) or len(data) < 2:
        raise ValueError(f"{path.name}: expected a header and rows of {len(head)} numbers")
    return {h: Waveform(data[:, 0], data[:, k], h) for k, h in enumerate(head) if k}


def run_verify(project_path: Path, out: Path, params: dict) -> dict:
    from quirket.compare import tube_error

    nets = _nets(params)
    tol = _num(params.get("tol_pct") or 1, "tol_pct") / 100
    slide = _num(params.get("slide_ps") or 50, "slide_ps") * 1e-12
    ref_kind = str(params.get("reference") or "ngspice").strip()
    pr = _load(project_path, params)
    circuit, r = pr.run(save_to=out / "result.qres")
    missing = [n for n in nets if n not in r._col]
    if missing:
        raise ValueError(f"no recorded net {missing[0]!r}")
    files = ["result.qres"]
    if ref_kind.lower() == "ngspice":
        from quirket.io import ngspice

        if not ngspice.available():
            raise ValueError("ngspice is not installed (install ngspice and InSpice, or give a CSV reference)")
        stop = r.stop
        ms = _num(params.get("maxstep_ns") or 1, "maxstep_ns") * 1e-9
        opts = "reltol=1e-5 abstol=1e-12 vntol=1e-8 rshunt=1e12"
        netlist = circuit.spice(title=f"{circuit.name} (Quirket app verify)", stop=stop, options=opts,
                                maxstep=ms, save=nets)
        (out / "reference.cir").write_text(netlist)
        files.append("reference.cir")
        import re

        raw = ngspice.run(netlist)
        ref = {n: raw[re.sub(r"[^A-Za-z0-9_]", "_", n).lower()] for n in nets}
        ref_name = ngspice.version() + f" ({opts}, max step {ms:g} s)"
    else:
        f = Path(ref_kind).expanduser()
        f = f if f.is_absolute() else Path(project_path).parent / f
        table = read_csv_reference(f)
        bad = [n for n in nets if n not in table]
        if bad:
            raise ValueError(f"{f.name} has no column {bad[0]!r}; columns: {sorted(table)}")
        ref = {n: table[n] for n in nets}
        ref_name = str(f)
    rows, ok = [], True
    for n in nets:
        q, g = r.v(n), ref[n]
        pp = float(g.max - g.min) or 1.0
        te = tube_error(q, g, slide)
        rows.append({"net": n, "pp_V": pp, "tube_err_V": te, "tube_err_rel": te / pp, "pass": te / pp <= tol})
        ok &= te / pp <= tol
    show = nets[0]
    return {"files": files, "summary": {
        "reference": ref_name, "tol_rel": tol, "slide_s": slide, "nets": rows, "pass": bool(ok),
        "chart": {"net": show, "series": {"Quirket": _trace(r.v(show)), "reference": _trace(ref[show])}}}}


def _verify_sparams(c, cond, out: Path, params: dict, tag: str) -> dict:
    from quirket.rf import touchstone

    ports = _nets(params, "ports")
    f = Path(str(params.get("reference") or "")).expanduser()
    f = f if f.is_absolute() else Path(c.project_root) / f
    if not f.is_file():
        raise ValueError(f"reference: no file {f}")
    ref = touchstone.read(f)
    if ref.n_ports != len(ports):
        raise ValueError(f"{f.name} has {ref.n_ports} ports; {len(ports)} nets given")
    tol = _num(params.get("tol_db") or 0.5, "tol_db")
    held = _hold_outside(c, np.asarray(ref.f), params)
    net = c.sparams(np.asarray(ref.f), c.port_nodes(ports), z0=float(np.atleast_1d(ref.z0)[0]),
                    unknown_tol_db=UNKNOWN_TOL_DB if held else None)
    unk = getattr(net, "unknown", None)
    def db(x):  # below -100 dB both are "nothing": a match next to 1e-12 is not a 200 dB error
        return 20 * np.log10(np.maximum(np.abs(x), 1e-5))

    n = len(ports)
    terms = [t.strip().upper() for t in str(params.get("terms") or "").split(",") if t.strip()]
    every = [f"S{i + 1}{j + 1}" for i in range(n) for j in range(n)]
    bad = [t for t in terms if t not in every]
    if bad:
        raise ValueError(f"terms: {bad[0]} is not one of {', '.join(every)}")
    bands = []
    for b in str(params.get("bands") or "").split(","):
        if b.strip():
            lo, sep, hi = b.strip().partition("-")
            if not sep:
                raise ValueError(f"bands: {b.strip()!r} is not lo-hi")
            bands.append((_num(lo, "bands"), _num(hi, "bands")))
    fr = np.asarray(ref.f)
    inb = np.zeros(fr.size, bool) if bands else np.ones(fr.size, bool)
    for lo, hi in bands:
        inb |= (fr >= lo) & (fr <= hi)
    if not inb.any():
        raise ValueError("bands: none of the reference's frequencies is inside them")
    rows, worst = [], 0.0
    for i in range(n):
        for j in range(n):
            name = f"S{i + 1}{j + 1}"
            ok = inb & ~unk[:, i, j] if unk is not None else inb  # held data: not judged
            d = float(np.max(np.abs(db(net.s[ok, i, j]) - db(ref.s[ok, i, j])))) if ok.any() else 0.0
            judged = (not terms or name in terms) and bool(ok.any())
            rows.append({"s": name, "max_db": d, "pass": d <= tol, "judged": judged,
                         "unknown_points": int((inb & ~ok).sum())})
            if judged:
                worst = max(worst, d)
    name = f"sparams{tag}.s{len(ports)}p"
    lbl = "S21" if len(ports) > 1 else "S11"
    touchstone.write(net, out / name, comments=f"Quirket S-parameters at {f.name}'s frequencies")
    return {"files": [name], "summary": {**cond,
        "reference": str(f), "tol_db": tol, "rows": rows, "worst_db": worst, "pass": worst <= tol,
        "terms": terms, "bands": bands, "points_judged": int(inb.sum()),
        **_unknown_summary(net, held, n),
        "freqs": [float(x) for x in ref.f],
        "db": {f"{lbl} Quirket": [float(x) for x in db(net.s[:, -1, 0])],
               f"{lbl} reference": [float(x) for x in db(ref.s[:, -1, 0])]}}}


run_sparams = _over_states(_sparams)
run_ber = _over_states(_ber)
run_verify_sparams = _over_states(_verify_sparams)


def run_compare(project_path: Path, out: Path, params: dict) -> dict:
    from quirket.compare import tube_error
    from quirket.results import load

    runs = Path(project_path).parent / "runs"
    res = {}
    for k in ("run_a", "run_b"):
        rid = str(params.get(k) or "").strip()
        f = (runs / rid / "result.qres").resolve()
        if not rid or f.parent.parent != runs.resolve() or not f.exists():
            raise ValueError(f"{k}: no transient run {rid!r} in this project")
        res[k] = load(f)
    nets = _nets(params)
    slide = _num(params.get("slide_ps") or 50, "slide_ps") * 1e-12
    rows = []
    for n in nets:
        if n not in res["run_a"]._col or n not in res["run_b"]._col:
            raise ValueError(f"net {n!r} is not in both runs")
        a, b = res["run_a"].v(n), res["run_b"].v(n)
        t = np.union1d(a.t, b.t)
        rows.append({"net": n, "max_abs_V": float(np.max(np.abs(a.at(t) - b.at(t)))),
                     "tube_err_V": tube_error(b, a, slide)})
    show = nets[0]
    return {"files": [], "summary": {"run_a": params["run_a"], "run_b": params["run_b"], "slide_s": slide,
                                     "nets": rows, "chart": {"net": show, "series": {
                                         "A": _trace(res["run_a"].v(show)), "B": _trace(res["run_b"].v(show))}}}}


RUNNERS = {"layout_effect": run_layout_effect, "ber": run_ber, "transient": run_transient, "sparams": run_sparams, "verify": run_verify,
           "verify_sparams": run_verify_sparams, "compare": run_compare}


class Runs:
    """Runs of one project: start one on a thread, list the library."""

    def __init__(self):
        self.active: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._procs: dict[str, subprocess.Popen] = {}
        self._cancelled: set[str] = set()

    def cancel(self, rid: str) -> dict:
        """Stop a run in progress; its folder keeps a manifest with status "cancelled"."""
        man = self.active.get(rid)
        if man is None or man["status"] != "running":
            raise ValueError(f"run {rid!r} is not running")
        self._cancelled.add(rid)
        p = self._procs.get(rid)
        if p is not None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        return {"id": rid, "status": "cancelling"}

    def start(self, project_path: Path, test: str, params: dict) -> dict:
        if test not in RUNNERS:
            raise ValueError(f"unknown test {test!r}; tests: {sorted(RUNNERS)}")
        extra = sorted(set(params or {}) - set(TESTS.get(test, {}).get("params", {})))
        if extra:  # a setting the test does not have would be ignored without a word
            raise ValueError(f"{TESTS[test]['title']} has no setting {', '.join(map(repr, extra))}; "
                             f"its settings: {', '.join(TESTS[test]['params'])}")
        with self._lock:
            if any(j["status"] == "running" for j in self.active.values()):
                raise ValueError("a run is already in progress")
            rid = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M%S") + "-" + test
            out = Path(project_path).parent / "runs" / rid
            k = 2
            while out.exists():
                out, k = out.with_name(f"{rid}-{k}"), k + 1
            out.mkdir(parents=True)
            man = {"id": out.name, "test": test, "title": TESTS[test]["title"], "params": params,
                   "project": str(project_path), "quirket": quirket_commit(),
                   "started": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                   "t0": time.time(), "status": "running"}
            self.active[out.name] = man
            _write(out, man)
        threading.Thread(target=self._work, args=(project_path, out, man), daemon=True).start()
        return man

    def _work(self, project_path, out, man):
        # each run is its own Python process, so it is exactly what `quirket run` gives
        # whatever the app has imported, and the app stays responsive while it runs
        t = time.time()
        try:
            p = subprocess.Popen([sys.executable, "-m", "quirket.app.runs", str(project_path), str(out),
                                  man["test"], json.dumps(man["params"])],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self._procs[man["id"]] = p
            if man["id"] in self._cancelled:  # cancelled before the process started
                p.terminate()
            _stdout, stderr = p.communicate()
            res = json.loads((out / "_result.json").read_text()) if (out / "_result.json").exists() else None
            if man["id"] in self._cancelled:
                man.update(status="cancelled", error="cancelled from the app")
            elif p.returncode != 0 or res is None or "error" in res:
                err = (res or {}).get("error") or (stderr.strip().splitlines() or ["the run stopped"])[-1]
                man.update(status="failed", error=err)
            else:
                man.update(res, status="done")
        except Exception as e:  # noqa: BLE001 - reported in the run's manifest and the app
            traceback.print_exc()
            man.update(status="failed", error=f"{type(e).__name__}: {e}")
        self._procs.pop(man["id"], None)
        (out / "_result.json").unlink(missing_ok=True)
        (out / "_progress.json").unlink(missing_ok=True)
        man["seconds"] = round(time.time() - t, 2)
        _write(out, man)

    def library(self, project_path: Path) -> list[dict]:
        base = Path(project_path).parent / "runs"
        out = []
        for m in base.glob("*/manifest.json"):
            try:
                man = json.loads(m.read_text())
            except (OSError, ValueError):
                continue
            man["dir"] = str(m.parent)
            if man.get("status") == "running" and man.get("id") not in self.active:
                man["status"] = "interrupted"  # started by an app that has since stopped
            out.append(man)
        return sorted(out, key=lambda x: (x.get("t0", 0.0), x.get("id", "")), reverse=True)

    def get(self, project_path: Path, rid: str) -> dict:
        d = (Path(project_path).parent / "runs" / rid).resolve()
        if d.parent != (Path(project_path).parent / "runs").resolve() or not (d / "manifest.json").exists():
            raise ValueError(f"no run {rid!r}")
        man = json.loads((d / "manifest.json").read_text())
        man["dir"] = str(d)
        if man.get("status") == "running":
            if rid not in self.active:
                man["status"] = "interrupted"
            else:
                man["progress"] = progress(d)
                man["elapsed"] = round(time.time() - man.get("t0", time.time()), 1)
        return man


def worker(argv=None) -> int:
    """``python -m quirket.app.runs PROJECT OUT TEST PARAMS_JSON``: one run, in its own process."""
    a = argv if argv is not None else sys.argv[1:]
    project_path, out, test, params = Path(a[0]), Path(a[1]), a[2], json.loads(a[3])
    _report_progress(out)
    try:
        res = RUNNERS[test](project_path, out, params)
    except Exception as e:  # noqa: BLE001 - handed back to the app as the run's error
        traceback.print_exc()
        res = {"error": f"{type(e).__name__}: {e}"}
    (out / "_result.json").write_text(json.dumps(res, default=str))
    return 1 if "error" in res else 0


def _report_progress(out: Path, every: float = 0.5):
    """Write ``_progress.json`` (simulated time over stop time) while a transient runs, so the
    app can show how far a run is. It only watches accepted steps; the results are unchanged."""
    from quirket.core.engine import Engine

    orig = Engine.run
    last = [0.0]

    def run(self, stop, record_idx, on_accept=None):
        def hook(t, x):
            now = time.time()
            if now - last[0] >= every:
                last[0] = now
                tmp = out / "_progress.json.tmp"
                tmp.write_text(json.dumps({"t": t, "stop": stop, "steps": self.stats["steps"]}))
                tmp.replace(out / "_progress.json")
            if on_accept:
                on_accept(t, x)

        return orig(self, stop, record_idx, hook)

    Engine.run = run


def progress(out: Path) -> dict | None:
    try:
        return json.loads((Path(out) / "_progress.json").read_text())
    except (OSError, ValueError):
        return None


def _write(out: Path, man: dict):
    tmp = out / "manifest.json.tmp"
    tmp.write_text(json.dumps(man, indent=1, default=str))
    tmp.replace(out / "manifest.json")


if __name__ == "__main__":
    raise SystemExit(worker())
