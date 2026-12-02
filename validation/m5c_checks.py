"""M5 stage C checks: routed traces in the netlist (signal nets), on the rev C example board.

Tolerances (stated before running, from the M5 milestone note and the decision
"Layout - traces in the netlist"):
* G5a, solver: every rev C net the layout step models, as extracted (lumped RLC cells), in a
  bench (1 V step with 0.5 ns rise through 50 ohm into the net's home pad; 1 kohm from every
  other pin node to ground). Quirket against ngspice on the identical netlist, at every pin node:
  largest error after a +/-50 ps time slide (tube error) at most 1 % of the ngspice
  peak-to-peak, and every 50 % crossing within 50 ps.
* G5b, lumped model: the same bench with each section as an exact distributed lossless line
  (same Z0 and delay, its DC R half at each end), solved in the frequency domain and inverted
  numerically, against Quirket's lumped cells: tube error at most 2 % of peak-to-peak, 50 %
  crossings within 50 ps. Holds for edges at least 10 cell delays long (0.5 ns at the default
  50 ps). (ngspice's T line was the first choice of reference; it stops with "timestep too
  small" on the 1 ps sections boards have.)
* G3a, plane resistance: a 20 mm x 2 mm copper strip with a 2 mm pad across each end, turned
  0, 30 and 45 degrees on the grid, against rho L / (w t) (L = 16 mm between pad edges): within
  1 % at cells of W/20 and W/40.
* G3b, plane mesh: rev C +5V (In2.Cu plane and tracks), every pin's resistance to the supply
  entry changes by at most 1 % from the default cell (0.1 mm) to half of it.
* Report: the rev C project with every signal net modelled and +5V as its plane; which nets are modelled or left as
  single nodes and why; the 8 channels still decode with 0 bit errors; how much the trace changes
  what the receivers see (largest difference between layout on and off at each receiver pin).

Usage: python validation/m5c_checks.py [g5|g3|report|all] [--run-id ID] [--nets PATTERN,...]
Outputs go to validation/runs/M5-layout/<run id>/ and the run note to
vault/Milestones/M5-layout/Runs/. Never edit those by hand; rerun this script.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np

from quirket.compare import edge_errors, tube_error
from quirket.core.block import Block
from quirket.core.circuit import Circuit
from quirket.core.waveform import Waveform
from quirket.layout.netlist import TraceNetwork

ROOT = Path(__file__).resolve().parent.parent
BOARD = ROOT / "boards" / "rs422_uart_revC" / "quirket.toml"
RUNS = ROOT / "validation" / "runs" / "M5-layout"
VAULT_RUNS = ROOT / "vault" / "Milestones" / "M5-layout" / "Runs"

T_SLIDE = 50e-12
V_TOL_A, V_TOL_B = 0.01, 0.02
RISE, T_ON, T_OFF, STOP = 0.5e-9, 1e-9, 11e-9, 25e-9
T_PER, DT_FFT = 100e-9, 2e-12  # exact reference: inverse FFT window and step
SIGMA = 10 / T_PER  # damping of the numerical Laplace inversion
R_SRC, R_LOAD = 50.0, 1e3
NG_OPTIONS = "reltol=1e-6 abstol=1e-12 vntol=1e-9"
Q_RELTOL = 1e-6


def commit() -> str:
    try:
        h = subprocess.check_output(["git", "rev-parse", "--short=10", "HEAD"], cwd=ROOT,
                                    text=True).strip()
        dirty = subprocess.call(["git", "diff", "--quiet", "HEAD", "--", "src"], cwd=ROOT)
        return h + ("-dirty" if dirty else "")
    except Exception:  # noqa: BLE001
        return "unknown"


class Bench(Block):
    """Step source into the home node, light loads on every other pin node."""

    def __init__(self, name, home, loads):
        super().__init__(name)
        self.home, self.loads = home, loads

    def build(self, b):
        pwl = [(0.0, 0.0), (T_ON, 0.0), (T_ON + RISE, 1.0), (T_OFF, 1.0), (T_OFF + RISE, 0.0)]
        b.vsource("src", "GND", pwl, name="VSRC")
        b.resistor("src", self.home, R_SRC, name="RSRC")
        for i, n in enumerate(self.loads):
            b.resistor(n, "GND", R_LOAD, name=f"RL{i}")


def _solve_chunk(model, nodes, ix, k, dim, s):
    from quirket.layout.netlist import TIE_R

    Y = np.zeros((len(s), dim, dim), complex)

    def g(i, j, y):
        Y[:, i, i] += y
        Y[:, j, j] += y
        Y[:, i, j] -= y
        Y[:, j, i] -= y

    def gnd(i, y):
        Y[:, i, i] += y

    for a, b in model.ties:
        g(ix[a], ix[b], 1 / TIE_R)
    for q, sec in enumerate(model.sections):
        x, y = k + 2 * q, k + 2 * q + 1
        r2 = max(sec.r / 2, TIE_R)
        g(ix[sec.a], x, 1 / r2)
        g(y, ix[sec.b], 1 / r2)
        if sec.c > 0:
            th = s * sec.td
            coth, csch = 1 / np.tanh(th), 1 / np.sinh(th)
            Y[:, x, x] += coth / sec.z0
            Y[:, y, y] += coth / sec.z0
            Y[:, x, y] -= csch / sec.z0
            Y[:, y, x] -= csch / sec.z0
        else:
            g(x, y, 1 / TIE_R)
    home = ix[model.net]
    gnd(home, 1 / R_SRC)
    for n in nodes:
        if n != model.net:
            gnd(ix[n], 1 / R_LOAD)
    X = (np.exp(-s * T_ON) - np.exp(-s * (T_ON + RISE)) - np.exp(-s * T_OFF)
         + np.exp(-s * (T_OFF + RISE))) / (RISE * s * s)
    rhs = np.zeros((len(s), dim), complex)
    rhs[:, home] = X / R_SRC
    return np.linalg.solve(Y, rhs[..., None])[..., 0]


def exact(model, nodes, t):
    """The bench with every section a distributed lossless line (exact), in the time domain.

    Nodal analysis at complex frequency s = sigma + j w, each section as its exact two-port
    admittance between its R/2 end resistors, the source's PWL transformed exactly; back to time
    by a damped inverse FFT (numerical Laplace inversion; aliasing below exp(-sigma T_PER)).
    """

    names = sorted({n for s_ in model.sections for n in (s_.a, s_.b)}
                   | {n for tie in model.ties for n in tie} | set(nodes))
    ix = {n: i for i, n in enumerate(names)}
    k = len(names)
    n_int = 2 * len(model.sections)  # x, y ends inside each section's R/2
    dim = k + n_int
    n_f = round(T_PER / DT_FFT)
    w = 2 * np.pi * np.fft.rfftfreq(n_f, DT_FFT)
    V = np.concatenate([_solve_chunk(model, nodes, ix, k, dim, SIGMA + 1j * w[i:i + 2000])
                        for i in range(0, len(w), 2000)])
    out = {}
    tt = np.arange(n_f) * DT_FFT
    for n in nodes:
        v = np.fft.irfft(V[:, ix[n]], n_f) * np.exp(SIGMA * tt) / DT_FFT
        out[n] = Waveform(tt[tt <= STOP], v[tt <= STOP], n)
    return out


def bench(model):
    c = Circuit(f"g5 {model.net}")
    nodes = sorted(set(model.pin_nodes.values()))
    loads = [n for n in nodes if n != model.net]
    c.add(Bench("bench", model.net, loads))
    c.add(TraceNetwork("trace", model))
    return c, nodes


def _key(n):
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in n).lower()


def compare_net(model, ngspice):
    c, nodes = bench(model)
    t0 = time.time()
    r = c.run(STOP, reltol=Q_RELTOL, record="all")
    t_q = time.time() - t0
    row = {"net": model.net, "sections": len(model.sections), "length_mm": model.length,
           "t_quirket_s": t_q, "nodes": {}}
    refs = {}
    cc, _ = bench(model)
    cc._elaborate()
    net = cc.spice(title=f"m5c {model.net}", stop=STOP, options=NG_OPTIONS, maxstep=10e-12,
                   save=nodes)
    t0 = time.time()
    ng = ngspice.run(net)
    refs["a"] = {n: ng[_key(n)] for n in nodes}
    row["t_ngspice_s"] = time.time() - t0
    t0 = time.time()
    refs["b"] = exact(model, nodes, None)
    row["t_exact_s"] = time.time() - t0
    ok_a = ok_b = True
    for n in nodes:
        q = r.v(n)
        nd = {}
        for tag, tol in (("a", V_TOL_A), ("b", V_TOL_B)):
            g = refs[tag][n]
            pp = g.max - g.min
            te = tube_error(q, g, T_SLIDE)
            de, n_ref, n_test = edge_errors(q, g, 0.5 * (g.max + g.min), min_sep=0.2e-9)
            ok = te / pp <= tol and de <= T_SLIDE and n_ref == n_test
            nd[tag] = {"pp_V": pp, "tube_err_rel": te / pp, "edge_err_s": de,
                       "crossings": [n_ref, n_test], "pass": bool(ok)}
            if tag == "a":
                ok_a &= ok
            else:
                ok_b &= ok
        row["nodes"][n] = nd
    row["pass_a"], row["pass_b"] = bool(ok_a), bool(ok_b)
    return row


def plot_net(model, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from quirket.io import ngspice

    c, nodes = bench(model)
    r = c.run(STOP, reltol=Q_RELTOL, record="all")
    c._elaborate()
    ng = ngspice.run(c.spice(stop=STOP, options=NG_OPTIONS, maxstep=10e-12, save=nodes))
    ex = exact(model, nodes, None)
    fig, ax = plt.subplots(len(nodes), 1, figsize=(9, 2.4 * len(nodes)), squeeze=False)
    for a, n in zip(ax[:, 0], nodes, strict=True):
        a.plot(ex[n].t * 1e9, ex[n].y, lw=2.5, alpha=0.4, label="exact distributed (G5b ref)")
        a.plot(ng[_key(n)].t * 1e9, ng[_key(n)].y, lw=1.2, label="ngspice, same netlist (G5a ref)")
        a.plot(r.v(n).t * 1e9, r.v(n).y, "--", lw=1, label="Quirket lumped cells")
        a.set_ylabel(f"{n} (V)", fontsize=8)
        a.set_xlim(0, 14)
    ax[0, 0].legend(fontsize=7)
    ax[-1, 0].set_xlabel("time (ns)")
    fig.suptitle(f"{model.net}: {len(model.sections)} sections, {model.length:.1f} mm", fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def strip_board(ang, length=20.0, width=2.0, pad=2.0):
    """A copper strip on F.Cu turned by ``ang`` degrees, a square pad across each end."""
    c, s_ = math.cos(math.radians(ang)), math.sin(math.radians(ang))

    def at(x, y):
        return 5 + x * c - y * s_, 5 + x * s_ + y * c

    w2 = width / 2
    pts = " ".join(f"(xy {at(x, y)[0]:.9f} {at(x, y)[1]:.9f})"
                   for x, y in ((0, -w2), (length, -w2), (length, w2), (0, w2)))
    fps = ""
    for ref, x in (("J1", pad / 2), ("J2", length - pad / 2)):
        px, py = at(x, 0)
        fps += (f'(footprint "x" (layer "F.Cu") (at {px} {py} {-ang}) (property "Reference" "{ref}")'
                f' (pad "1" smd rect (at 0 0 {-ang}) (size {pad} {width}) (layers "F.Cu")'
                f' (net 1 "P")))\n')
    return f"""(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 1.51) (epsilon_r 4.5))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "P")
  {fps}
  (zone (net 1) (net_name "P") (layer "F.Cu") (filled_polygon (layer "F.Cu") (pts {pts})))
)"""


def g3(out: Path):
    from quirket.io.kicad_pcb import read_pcb
    from quirket.layout import build_graph
    from quirket.layout.plane import extract_power
    from quirket.layout.stackup import RHO_CU, Stackup
    from quirket.project import load

    res = {"strips": [], "revc": {}}
    ref = RHO_CU * 16e-3 / (2e-3 * 35e-6)
    for ang in (0, 30, 45):
        path = out / f"strip_{ang}.kicad_pcb"
        path.write_text(strip_board(ang))
        pcb = read_pcb(path)
        st, g = Stackup.from_pcb(pcb), build_graph(pcb, "P")
        for h in (0.1, 0.05):
            m = extract_power(pcb, st, g, "P", [("J1", "1"), ("J2", "1")], ("J1", "1"), h=h)
            r = m.resistance("P", "P@J2.1")
            res["strips"].append({"angle_deg": ang, "cell_mm": h, "R_ohm": r, "ref_ohm": ref,
                                  "err_rel": r / ref - 1, "pass": abs(r / ref - 1) <= 0.01})
        path.unlink()
    p = load(BOARD)
    nl = p.read_netlist()
    pcb = read_pcb(p.file("pcb"))
    st, g = Stackup.from_pcb(pcb), build_graph(pcb, "+5V")
    pins = sorted(nl.nets["+5V"])
    p.build()
    rows = p.rows
    blockless = {r_.ref for r_ in rows if not r_.blocks}
    home = next(x for x in pins if x[0] in blockless)
    per_h = {}
    for h in (0.2, 0.1, 0.05):
        t0 = time.time()
        m = extract_power(pcb, st, g, "+5V", pins, home, h=h)
        per_h[h] = {n: m.resistance("+5V", n) for n in sorted(set(m.pin_nodes.values()))
                    if n != "+5V"}
        res["revc"][str(h)] = {"cells": m.cells, "t_s": time.time() - t0, "notes": m.notes,
                               "R_ohm": per_h[h]}
    ch = {n: per_h[0.05][n] / per_h[0.1][n] - 1 for n in per_h[0.1]}
    res["revc"]["home"] = f"{home[0]}.{home[1]}"
    res["revc"]["change_0.1_to_0.05"] = ch
    res["pass_a"] = all(x["pass"] for x in res["strips"])
    res["pass_b"] = all(abs(v) <= 0.01 for v in ch.values())
    (out / "g3.json").write_text(json.dumps(res, indent=1))
    return res


def models_of(nets):
    from quirket.project import load

    p = load(BOARD)
    p.layout_override = {"nets": nets}
    t0 = time.time()
    p.build()
    return p, time.time() - t0


def g5(out: Path, nets):
    from quirket.io import ngspice

    path = out / "g5.json"
    res = json.loads(path.read_text()) if path.exists() else {"rows": []}
    done = {r_["net"] for r_ in res["rows"]}
    p, t_build = models_of(nets)
    res["t_build_s"] = t_build
    res["skipped"] = p.layout.skipped
    res["ngspice"] = ngspice.version()
    for q, m in p.layout.models.items():
        if q in done:
            continue
        row = compare_net(m, ngspice)
        res["rows"].append(row)
        print(f"{q}: G5a {'pass' if row['pass_a'] else 'FAIL'}, "
              f"G5b {'pass' if row['pass_b'] else 'FAIL'}", flush=True)
        path.write_text(json.dumps(res, indent=1))
    worst = max(res["rows"], key=lambda r_: max(v["b"]["tube_err_rel"]
                                                 for v in r_["nodes"].values()))
    if worst["net"] in p.layout.models:
        plot_net(p.layout.models[worst["net"]], out / "g5_worst.png")
    res["worst_b"] = worst["net"]
    res["pass_a"] = all(r_["pass_a"] for r_ in res["rows"])
    res["pass_b"] = all(r_["pass_b"] for r_ in res["rows"])
    (out / "layout_table.md").write_text(p.layout.table() + "\n")
    path.write_text(json.dumps(res, indent=1))
    return res


def report(out: Path, nets):
    """Rev C with layout on and off: decode check and the change at each receiver pin."""
    from quirket.project import load

    path = out / "report.json"
    res = {}
    runs = {}
    for tag, override in (("off", {}), ("on", {"nets": nets, "power": ["+5V"]})):
        p = load(BOARD)
        p.layout_override = override
        t0 = time.time()
        c, r = p.run()
        res[f"t_run_{tag}_s"] = time.time() - t0
        res[f"steps_{tag}"] = r.stats["steps"]
        res[f"decode_{tag}"] = decode(c, r)
        runs[tag] = (p, c, r)
    p_on, _c_on, r_on = runs["on"]
    _p_off, _c_off, r_off = runs["off"]
    diffs = {}
    for q, m in p_on.layout.models.items():
        for (ref, pin), node in m.pin_nodes.items():
            if node == q:
                continue
            try:
                a, b = r_on.v(node), r_off.v(q)
            except KeyError:
                continue
            t = a.t
            d = np.abs(a.y - b.at(t))
            diffs[f"{ref}.{pin} ({q})"] = {"max_dV": float(d.max()),
                                          "pp_V": float(b.max - b.min)}
    res["pin_diffs"] = diffs
    droop = {}
    for q, pm in p_on.layout.power.items():
        for (ref, pin), node in sorted(pm.pin_nodes.items()):
            if node != q:
                w = r_on.v(node)
                droop[f"{ref}.{pin}"] = {"R_ohm": pm.resistance(q, node),
                                         "min_V": float(w.y.min()), "mean_V": float(w.y.mean())}
    res["power"] = droop
    res["modelled"] = sorted(p_on.layout.models)
    res["skipped"] = p_on.layout.skipped
    res["pass"] = all(v["errors"] == 0 for k in ("decode_off", "decode_on")
                      for v in res[k].values())
    path.write_text(json.dumps(res, indent=1))
    return res


def decode(circuit, r):
    """Per channel: bit errors MCU -> far end and far end -> MCU, plus framing errors."""
    from quirket.digital import bit_errors

    out = {}
    mcu = r.block("MEGA")
    for ch, u in enumerate(mcu.channels(), start=1):
        far = r.block(f"F{ch}RX")
        e_out, n_out = bit_errors(circuit.data[ch], bytes(far.received))
        e_in, n_in = bit_errors(circuit.data[ch], bytes(u.received))
        fe = u.framing_errors + far.framing_errors
        out[ch] = {"tx": [e_out, n_out], "rx": [e_in, n_in], "framing": fe,
                   "errors": e_out + e_in + fe}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="?", default="all", choices=["g5", "g3", "report", "all"])
    ap.add_argument("--run-id", default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m5c-checks")
    ap.add_argument("--nets", default="all")
    a = ap.parse_args(argv)
    nets = a.nets.split(",")
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    meta_path = out / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    meta.update({"commit": commit(), "python": sys.version.split()[0], "nets": nets})
    meta_path.write_text(json.dumps(meta, indent=1))
    if a.what in ("g5", "all"):
        r = g5(out, nets)
        print(f"G5a {'pass' if r['pass_a'] else 'FAIL'}, G5b {'pass' if r['pass_b'] else 'FAIL'}")
    if a.what in ("g3", "all"):
        r = g3(out)
        print(f"G3a {'pass' if r['pass_a'] else 'FAIL'}, G3b {'pass' if r['pass_b'] else 'FAIL'}")
    if a.what in ("report", "all"):
        r = report(out, nets)
        print(f"report: decode {'pass' if r['pass'] else 'FAIL'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
