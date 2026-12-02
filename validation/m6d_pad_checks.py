"""A track crossing a pad: board RF lines join a part's pad mid-line, checked against openEMS.

The M5 net graph splits a track where it runs across a pad of its net, and the pad joins there.
The track keeps its own width through the pad; M5 adds the pad's excess capacitance
(C'(pad width) - C'(track width)) x pad length as a shunt at the junction, without the lower
inductance. Both that and a bare junction are compared. This check tests both halves on the synthetic board of
`validation/benches/openems_crossed_pad.py`: a 40 mm, 0.36 mm microstrip on 0.2 mm FR4 (er 4.3),
lossless in the reference, crossed mid-line by a 0.6 mm square pad. That pad is either bare or
R1's pad, with R1 = 100 ohm to ground. Quirket runs with `[rf] board_lines` (RF source and load
at the two ends). Ratios of S-parameters from the same port setup cancel port and loss effects:

- Gamma = S11(shunt) / S21(pad): the shunt's reflection. Its phase moves by 2 beta d if the pad
  joins d away from where it is (75 degrees at 10 GHz for 1 mm).
- T = S21(shunt) / S21(pad).

Tolerances, stated before the run, from 3 to 10 GHz (the bench's lumped ports and 0.2 mm
resistor column add about 0.15 nH, 4 degrees on Gamma at 10 GHz):

P1  the bare pad's change of S21 (pad / no pad), Quirket against openEMS: at most 0.1 dB and
    2 degrees. Gated with M5's pad capacitance; the bare junction (Quirket: no change) is
    reported beside it. (The variant was added after M5 added the shunt, before any results.)
P2  Gamma, Quirket against openEMS: at most 0.5 dB and 6 degrees
P3  T, Quirket against openEMS: at most 0.1 dB and 3 degrees

Lumped trace cells (no `board_lines`) are not gated. Their cutoff is below 10 GHz here.

Usage: python validation/m6d_pad_checks.py [--run-id ID]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from m6d_checks import RUNS, VAULT_RUNS, commit

REF = RUNS / "ref" / "openems_crossed_pad.json"
F_MIN = 3e9
TOL = {"P1": (0.1, 2.0), "P2": (0.5, 6.0), "P3": (0.1, 3.0)}

PCB = """(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 0.2) (epsilon_r 4.3) (loss_tangent 0))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/RF") (net 2 "GND")
  (footprint "Connector:SMA" (layer "F.Cu") (at 5 10) (property "Reference" "J1")
    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu") (net 1 "/RF")))
  (footprint "Connector:SMA" (layer "F.Cu") (at 45 10) (property "Reference" "J2")
    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu") (net 1 "/RF")))
  (footprint "R:0402" (layer "F.Cu") (at 25 10.75) (property "Reference" "R1")
    (pad "1" smd rect (at 0 -0.75) (size 0.6 0.6) (layers "F.Cu") (net 1 "/RF"))
    (pad "2" smd rect (at 0 0.75) (size 0.6 0.6) (layers "F.Cu") (net 2 "GND")))
  (segment (start 5 10) (end 45 10) (width 0.36) (layer "F.Cu") (net 1))
  (zone (net 2) (net_name "GND") (layer "B.Cu")
    (filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 50 0) (xy 50 20) (xy 0 20))))
)
"""


def quirket_s(r_ohm: float, f, pad_c: bool = True) -> tuple:
    """(S11, S21, trace model) of the board with R1 = r_ohm, through the layout path.
    ``pad_c=False`` drops the crossed pad's excess shunt C (a bare junction)."""
    from quirket.blocks.passive import Resistor
    from quirket.io.kicad import Component, Netlist, Rule, build_circuit
    from quirket.io.kicad_pcb import read_pcb
    from quirket.layout.netlist import LayoutOptions, apply_layout, split_netlist
    from quirket.rf.blocks import RFLoad, RFSource
    from quirket.rf.board import distribute

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "pad.kicad_pcb"
        p.write_text(PCB)
        pcb = read_pcb(p)
    comps = {"J1": Component("J1", "src", pins={"1": "/RF"}),
             "J2": Component("J2", "load", pins={"1": "/RF"}),
             "R1": Component("R1", "r", pins={"1": "/RF", "2": "GND"})}
    nl = Netlist("pad", comps, {"/RF": [("J1", "1"), ("J2", "1"), ("R1", "1")],
                                "GND": [("R1", "2")]})

    def blocks(c, pins):
        if c.ref == "J1":
            return [RFSource("J1", out=pins["1"], f=5e9, p_dbm=0.0)]
        if c.ref == "J2":
            return [RFLoad("J2", inp=pins["1"])]
        return [Resistor("R1", a=pins["1"], b=pins["2"], value=r_ohm)]

    c, rows = build_circuit(split_netlist(nl, {"RF"}), [Rule("parts", lambda c: True, blocks)])
    rep = apply_layout(c, rows, nl, pcb, ["RF"], LayoutOptions(nets="all"))
    m = rep.models["RF"]
    if not pad_c:
        m.shunts = [x for x in m.shunts if x[0] != m.pin_nodes[("R1", "1")]]
    if distribute(c, rep, pcb) != ["RF"]:
        raise RuntimeError("RF was not made into lines")
    s = c.run(1e-8, rf_points=3).rf.snapshot(0.0, f).s
    return s[:, 0, 0], s[:, 1, 0], rep.models["RF"]


def worst(a, b):
    """(max |dB|, max |degrees|) of a / b."""
    q = np.asarray(a) / np.asarray(b)
    return float(np.max(np.abs(20 * np.log10(np.abs(q))))), \
        float(np.max(np.abs(np.degrees(np.angle(q)))))


def check(name, got, tol, **extra):
    ok = got[0] <= tol[0] and got[1] <= tol[1]
    return {"check": name, "db": got[0], "deg": got[1], "tol_db": tol[0], "tol_deg": tol[1],
            "pass": bool(ok), **extra}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id",
                    default=dt.datetime.now(dt.UTC).strftime("%Y%m%d") + "-m6d-crossed-pad")
    a = ap.parse_args(argv)
    ref = json.loads(REF.read_text())
    runs = ref["runs"]

    def cx(key, which):
        return np.array([complex(*v) for v in runs[key][which]])

    f = np.array(runs["line"]["f_hz"])
    sel = f >= F_MIN
    f = f[sel]
    o = {k: (cx(k, "s11")[sel], cx(k, "s21")[sel]) for k in runs}
    _q11_pad, q21_pad, _ = quirket_s(1e10, f)
    q11_sh, q21_sh, model = quirket_s(100.0, f)
    _b11, b21_pad, _ = quirket_s(1e10, f, pad_c=False)
    pad_q = q21_pad / b21_pad  # Quirket's pad change: with its excess C against without
    gam_o, gam_q = o["shunt"][0] / o["pad"][1], q11_sh / q21_pad
    t_o, t_q = o["shunt"][1] / o["pad"][1], q21_sh / q21_pad
    # mesh change on magnitudes only: the coarse mesh's phase velocity differs (no coarse pad
    # run to cancel it), so its phases are not comparable one to one
    mesh = (worst(np.abs(o["shunt"][0]), np.abs(o["shunt_coarse"][0]))[0],
            worst(np.abs(o["shunt"][1]), np.abs(o["shunt_coarse"][1]))[0])
    pad_o = o["pad"][1] / o["line"][1]
    bare = worst(np.ones_like(pad_o), pad_o)
    res = [check("P1 bare pad: S21 with the pad / without, Quirket (pad C) vs openEMS",
                 worst(pad_q, pad_o), TOL["P1"],
                 bare_junction={"db": bare[0], "deg": bare[1],
                                "pass": bool(bare[0] <= TOL["P1"][0] and bare[1] <= TOL["P1"][1])}),
           check("P2 shunt reflection S11(shunt) / S21(pad), Quirket vs openEMS",
                 worst(gam_q, gam_o), TOL["P2"]),
           check("P3 shunt transmission S21(shunt) / S21(pad), Quirket vs openEMS",
                 worst(t_q, t_o), TOL["P3"])]
    ok = all(r["pass"] for r in res)
    r = {"commit": commit(), "checks": res, "pass": ok, "mesh_change_gamma": mesh,
         "pad_shunt_f": [list(x) for x in model.shunts],
         "pad_join": {f"{k[0]}.{k[1]}": v for k, v in model.pin_nodes.items()},
         "gamma_db_10ghz": {"openems": float(20 * np.log10(abs(gam_o[-1]))),
                            "quirket": float(20 * np.log10(abs(gam_q[-1])))}}
    out = RUNS / a.run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(r, indent=1))
    write_note(out, a.run_id, r)
    return 0 if ok else 1


def write_note(out, run_id, r):
    rows = [f"| {c['check']} | {c['db']:.3f} dB, {c['deg']:.2f} deg | {c['tol_db']:g} dB, "
            f"{c['tol_deg']:g} deg | {'pass' if c['pass'] else 'FAIL'} |" for c in r["checks"]]
    m = r["mesh_change_gamma"]
    b = r["checks"][0]["bare_junction"]
    text = "\n".join([
        "---", "milestone: M6-rf", f"run_id: {run_id}", f"commit: {r['commit']}",
        f"result: {'pass' if r['pass'] else 'fail'}", "---",
        f"# Run {run_id}: does a track crossing a pad join it in the right place?", "",
        "> Generated by `validation/m6d_pad_checks.py`. Do not type result numbers by hand.", "",
        ("- **Question:** When a track runs across a pad, the net graph joins the pad there as a "
         "bare junction. Does that give a 3D field solver's S-parameters with `[rf] "
         "board_lines`, with the pad's extra copper left out and the part on it in the right "
         "place?"),
        ("- **Setup:** 40 mm, 0.36 mm microstrip on 0.2 mm FR4, crossed mid-line by a 0.6 mm "
         "pad, either bare or with a 100 ohm shunt to ground. Ratios of S-parameters from "
         "3 to 10 GHz."),
        ("- **Reference:** openEMS FDTD (`validation/benches/openems_crossed_pad.py`), lossless, "
         "lumped ports."),
        "- **Tolerance (stated before the run):** in the script's docstring.",
        f"- **Commit:** {r['commit']}", "", "## Result", "",
        "| check | worst | tolerance | verdict |", "|---|---|---|---|", *rows, "",
        (f"Reference mesh change (shunt, 50 to 30 um cells): |S11| {m[0]:.3f} dB, |S21| "
         f"{m[1]:.3f} dB (magnitudes; the coarse mesh's phase velocity differs)."),
        (f"P1 with a bare junction instead (no pad C): {b['db']:.3f} dB, {b['deg']:.2f} deg, "
         f"{'pass' if b['pass'] else 'FAIL'}. Pad shunt: {r['pad_shunt_f']}."),
        f"Pins joined at: {r['pad_join']}.", "",
        "## Verdict and next step", "",
        ("All checks pass. A pad crossed by a track joins at the crossing, and the junction "
         "with M5's excess pad capacitance matches the field solver for a 0.6 mm pad on a "
         "0.36 mm line up to 10 GHz. Larger steps in width are not covered."
         if r["pass"] else "Not passed; see FAIL rows."),
    ]) + "\n"
    (out / "run.md").write_text(text)
    if not run_id.startswith("scratch"):
        VAULT_RUNS.mkdir(parents=True, exist_ok=True)
        (VAULT_RUNS / f"Run {run_id}.md").write_text(text)
    print(text)


if __name__ == "__main__":
    sys.exit(main())
