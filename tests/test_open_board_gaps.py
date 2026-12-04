"""Gaps found trialling Quirket on an outside KiCad 5 board: legacy PCB files, ports named by a
part's pin, parts' own parasitics and coils described by their winding. No board files here;
the KiCad 5 snippets below are written for the tests."""

from __future__ import annotations

import math

import numpy as np
import pytest

from quirket import project as qp
from quirket import testing
from quirket.blocks import Capacitor, Inductor, Resistor
from quirket.core.circuit import Circuit
from quirket.io.kicad_pcb import crosscheck, netlist_from_pcb, read_pcb
from quirket.parts import coils

# a KiCad 5 board: a module (not footprint), a legacy arc (centre, start, angle), a REF** hole
PCB5 = """(kicad_pcb (version 20171130) (host pcbnew 5.1.5)
  (layers (0 F.Cu signal) (31 B.Cu signal) (44 Edge.Cuts user))
  (net 0 "") (net 1 GND) (net 2 "Net-(C1-Pad1)")
  (module Capacitors_SMD:C_0805 (layer F.Cu) (tedit 0) (tstamp 1)
    (at 10 20 90)
    (fp_text reference C1 (at 0 0) (layer F.SilkS))
    (fp_text value 1nF (at 0 0) (layer F.Fab))
    (fp_arc (start 0 0) (end 1 0) (angle 90) (layer F.CrtYd) (width 0.05))
    (pad 1 smd rect (at -1 0 90) (size 1 1) (layers F.Cu) (net 2 "Net-(C1-Pad1)"))
    (pad 2 smd rect (at 1 0 90) (size 1 1) (layers F.Cu) (net 1 GND)))
  (module Mounting_Holes:MountingHole_3.2mm_M3_Pad (layer F.Cu) (tedit 0) (tstamp 2)
    (at 30 30)
    (fp_text reference REF** (at 0 0) (layer F.SilkS))
    (fp_text value Hole (at 0 0) (layer F.Fab))
    (pad 1 thru_hole circle (at 0 0) (size 6 6) (drill 3.2) (layers *.Cu) (net 1 GND)))
  (gr_arc (start 0 0) (end 5 0) (angle -90) (layer Edge.Cuts) (width 0.15))
  (gr_line (start 0 0) (end 5 0) (layer Edge.Cuts) (width 0.15))
)"""


def test_a_kicad5_pcb_reads_its_modules_and_legacy_arcs(tmp_path):
    f = tmp_path / "b.kicad_pcb"
    f.write_text(PCB5)
    pcb = read_pcb(f)
    c1 = pcb.footprints["C1"]
    assert (c1.value, c1.lib_id) == ("1nF", "Capacitors_SMD:C_0805")
    assert {p.number: p.net for p in c1.pads} == {"1": "Net-(C1-Pad1)", "2": "GND"}
    assert c1.body  # the courtyard arc was read
    arc = next(t for t in pcb.outline if t.mid is not None)
    # centre (0, 0), from (5, 0) through 90 degrees: a quarter circle of radius 5
    assert (arc.x1, arc.y1) == (5, 0)
    assert math.hypot(arc.x2, arc.y2) == pytest.approx(5)
    assert math.hypot(*arc.mid) == pytest.approx(5)
    assert arc.length == pytest.approx(5 * math.pi / 2)
    # the REF** hole is on the board only: not a part, not a schematic mismatch
    nl = netlist_from_pcb(f)
    assert sorted(nl.components) == ["C1"]
    assert crosscheck(nl, pcb).clean


NET = '''(export (version "D") (components (comp (ref "J1") (value "SMA")) (comp (ref "R1") (value "50"))
(comp (ref "J2") (value "SMA")))
(nets (net (code "1") (name "Net-(J1-Pad1)") (node (ref "J1") (pin "1")) (node (ref "R1") (pin "1")))
(net (code "2") (name "Net-(J2-Pad1)") (node (ref "J2") (pin "1")) (node (ref "R1") (pin "2")))
(net (code "3") (name "GND") (node (ref "J1") (pin "2")) (node (ref "J2") (pin "2")))))'''
TOML = '''[board]
name = "pad"
netlist = "b.net"

[bench.rf.drive]
"J1.1" = { rf = 10e6, dbm = 0 }
"J2.1" = { load = 50 }
'''
TEST = '''def through(t):
    t.number("S21", t.run(stop=1e-6, bench="").gain_db("J1.1", "J2.1", 10e6), "dB")
    t.number("out", float(t.run(stop=1e-6).rf.dbm("J2.1").at(0.5e-6)), "dBm")
'''


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "b.net").write_text(NET)
    (tmp_path / "quirket.toml").write_text(TOML)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "through.py").write_text(TEST)
    return tmp_path


def test_a_part_pin_names_an_unnamed_net(proj, tmp_path):
    pr = qp.load(proj / "quirket.toml")
    pr.build()
    assert pr.port_node("J1.1") == "Net-(J1-Pad1)"
    assert pr.port_node("Net-(J2-Pad1)") == "Net-(J2-Pad1)"  # a net's own name still works
    assert pr.port_node("J9.1") == "J9.1"  # not a pin: left as it is
    # tests and bench drives take the pin too
    (tmp_path / "out").mkdir()
    r = testing.run(proj / "quirket.toml", tmp_path / "out", "tests/through.py:through", {"bench": "rf"})
    got = {i["name"]: i["value"] for i in r["summary"]["results"]}
    assert got["S21"] == pytest.approx(20 * math.log10(2 / 3), abs=1e-6)  # 50 ohm in series
    assert got["out"] == pytest.approx(20 * math.log10(2 / 3), abs=0.01)


def _ac(block, f):
    c = Circuit("t")
    c.add(Resistor("RS", "IN", "A", 50.0))
    c.add(block)
    return c.sparams(f, ["A"]).s[:, 0, 0]


def test_capacitor_esl_and_esr_set_its_self_resonance():
    c = Capacitor("C1", "A", "GND", 100e-12, esl=1e-9, esr=0.2)
    f0 = 1 / (2 * math.pi * math.sqrt(1e-9 * 100e-12))
    z = 50 * (1 + _ac(c, [f0])) / (1 - _ac(c, [f0]))
    assert z[0] == pytest.approx(0.2, abs=1e-6)  # at resonance only the ESR is left


def test_inductor_losses_and_self_capacitance():
    L, rs, cp, rp = 1e-6, 0.5, 2e-12, 20e3
    f = np.array([1e6, 50e6])
    s = _ac(Inductor("L1", "A", "GND", L, rs=rs, cp=cp, rp=rp), f)
    w = 2 * math.pi * f
    want = 1 / (1 / (rs + 1j * w * L) + 1j * w * cp + 1 / rp)
    assert 50 * (1 + s) / (1 - s) == pytest.approx(want, rel=1e-9)


@pytest.mark.reference
def test_lossy_parts_and_coils_match_ngspice():
    """A ladder of lossy parts and wound coils, Quirket AC against ngspice .ac (1e-6 relative)."""
    from quirket.io import ngspice

    c = Circuit("ladder")
    c.add(Resistor("RS", "IN", "A", 50.0))
    c.add(Capacitor("C1", "A", "GND", 220e-12, esl=0.8e-9, esr=0.05))
    c.add(coils.AirCoil("L1", "A", "B", turns=12, former_d=5e-3, wire_d=0.6e-3, pitch=0.8e-3, rp=30e3))
    c.add(coils.ToroidCoil("L2", "B", "C", al=11.5e-9, turns=15, cp=1.5e-12))
    c.add(Inductor("L3", "C", "OUT", 1e-6, rs=0.3, cp=1e-12, rp=50e3))
    c.add(Resistor("RL", "OUT", "GND", 50.0))
    f = np.linspace(1e6, 300e6, 61)
    r = c.ac(f, {"IN": 1.0})
    net = c.spice().replace(
        ".end", "Iac 0 IN DC 0 AC 1\n.options temp=26.85 tnom=26.85\n.ac lin 61 1e6 300e6\n.end")
    _, d = ngspice.run_ac(net)
    for n in ("A", "B", "C", "OUT"):
        ref = d[n.lower()]
        assert np.abs(r.v(n) - ref).max() <= 1e-6 * np.abs(ref).max()


def test_skin_effect_tends_to_dc_and_to_the_thin_skin_limit():
    r_dc = coils.RHO_CU / (math.pi * 0.3e-3**2)
    assert coils.wire_resistance(1, 0.6e-3, 0) == pytest.approx(r_dc)
    assert coils.wire_resistance(1, 0.6e-3, 100.0) == pytest.approx(r_dc, rel=1e-6)
    delta = math.sqrt(coils.RHO_CU / (math.pi * 1e9 * coils.MU0))
    assert coils.wire_resistance(1, 0.6e-3, 1e9) == pytest.approx(r_dc * (0.3e-3 / (2 * delta) + 0.25), rel=2e-3)


def test_air_coil_against_wheeler_and_a_long_solenoid():
    # a long thin coil: Nagaoka's coefficient tends to 1, the infinite solenoid
    assert coils.nagaoka(1e-3, 1.0) == pytest.approx(1 - 8 * 1e-3 / (3 * math.pi * 1.0), rel=1e-4)
    # Wheeler's formula (1928, within about 1 % for length > 0.4 diameter) for the current sheet
    n, d, p = 12, 5.6e-3, 0.77e-3
    a_in, l_in = d / 2 / 0.0254, n * p / 0.0254
    wheeler = a_in**2 * n**2 / (9 * a_in + 10 * l_in) * 1e-6
    sheet = coils.MU0 * math.pi * (d / 2) ** 2 * n**2 / (n * p) * coils.nagaoka(d / 2, n * p)
    assert sheet == pytest.approx(wheeler, rel=0.01)
    coil = coils.AirCoil("L1", "A", "B", turns=n, former_d=5e-3, wire_d=0.6e-3, pitch=p)
    v = coil.values()
    assert v["l"] < sheet  # round, spaced wire: less than the current sheet (Rosa)
    assert v["cp"] == pytest.approx(0.27e-12, rel=0.05)


def test_toroid_coil_is_al_times_turns_squared():
    t = coils.ToroidCoil("L1", "A", "B", al=11.5e-9, turns=10)
    assert t.values()["l"] == pytest.approx(1.15e-6)


def test_coils_are_library_parts_a_project_can_name(tmp_path):
    from quirket.library import LIBRARY

    blocks = LIBRARY["AIRCOIL"].make("L4", {"1": "A", "2": "B"}, turns=12, pitch=0.8e-3)
    assert blocks[0].category == "inductor"
    assert blocks[0].values()["l"] > 0


def test_the_command_line_runs_a_projects_test(proj, tmp_path, capsys):
    from quirket.cli import main

    assert main(["test", str(proj)]) == 0
    assert "tests/through.py:through" in capsys.readouterr().out
    (proj / "tests" / "limit.py").write_text(
        "def low(t, limit=-4.0):\n"
        "    g = t.run(stop=1e-6).gain_db('J1.1', 'J2.1', 1e6)\n"
        "    t.check('above the limit', g > limit, f'{g:.2f} dB')\n")
    assert main(["test", str(proj), "low", "-o", str(tmp_path / "o1")]) == 0
    assert "[pass] above the limit" in capsys.readouterr().out
    assert main(["test", str(proj), "low", "--set", "limit=-3", "-o", str(tmp_path / "o2")]) == 1
    assert "FAIL" in capsys.readouterr().out
    # with no -o, the run goes into the project's run library and the app lists it
    from quirket.app.runs import Runs

    assert main(["test", str(proj), "low"]) == 0
    lib = Runs().library(proj / "quirket.toml")
    assert [(m["test"], m["status"]) for m in lib] == [("tests/limit.py:low", "done")]
    assert lib[0]["summary"]["pass"] and (proj / "runs" / lib[0]["id"] / "result.qres").exists()



def test_a_sweep_runs_as_separate_jobs_on_the_cores_asked_for(proj, tmp_path, capsys):
    from quirket.cli import main

    (proj / "tests" / "limit.py").write_text(
        "def low(t, limit=-4.0):\n"
        "    g = t.run(stop=1e-6).gain_db('J1.1', 'J2.1', 1e6)\n"
        "    t.check('above the limit', g > limit, f'{g:.2f} dB')\n")
    out = tmp_path / "sw"
    assert main(["test", str(proj), "low", "--sweep", "limit=-4,-3", "--jobs", "2",
                 "-o", str(out)]) == 1  # one of the two fails its check
    text = capsys.readouterr().out
    assert "2 runs on" in text and text.count("\nPASS\n") == 1 and text.count("\nFAIL\n") == 1
    assert (out / "limit=-4" / "result.qres").exists() and (out / "limit=-3" / "result.qres").exists()
    import json

    man = json.loads((out / "limit=-3" / "manifest.json").read_text())
    assert man["status"] == "done" and man["summary"]["pass"] is False  # results kept with -o


def test_jobs_default_to_one_core_and_auto_leaves_two(monkeypatch):
    import os

    from quirket.parallel import resolve_jobs

    monkeypatch.delenv("QUIRKET_JOBS", raising=False)
    assert resolve_jobs() == 1
    assert resolve_jobs("auto") == max(1, (os.cpu_count() or 1) - 2)
    assert resolve_jobs(10**6) == os.cpu_count()
    monkeypatch.setenv("QUIRKET_JOBS", "3")
    assert resolve_jobs() == min(3, os.cpu_count())
    with pytest.raises(ValueError):
        resolve_jobs(0)


LC_NET = '''(export (version "D") (components (comp (ref "J1") (value "SMA")) (comp (ref "L1") (value "1uH"))
(comp (ref "C1") (value "470pF")) (comp (ref "C2") (value "47pF")) (comp (ref "J2") (value "SMA")))
(nets (net (code "1") (name "Net-(J1-Pad1)") (node (ref "J1") (pin "1")) (node (ref "L1") (pin "1"))
 (node (ref "C2") (pin "1")))
(net (code "2") (name "Net-(J2-Pad1)") (node (ref "J2") (pin "1")) (node (ref "L1") (pin "2"))
 (node (ref "C1") (pin "1")) (node (ref "C2") (pin "2")))
(net (code "3") (name "GND") (node (ref "J1") (pin "2")) (node (ref "J2") (pin "2")) (node (ref "C1") (pin "2")))))'''


@pytest.mark.reference
def test_verify_sparams_against_ngspice(tmp_path):
    """The app's S-parameter verification with ngspice as the reference: an LC section with a
    lossy coil and capacitor ESL, named by connector pins. Tolerance 1e-3 dB (both solve the
    same netlist)."""
    from quirket.app.runs import run_verify_sparams

    (tmp_path / "b.net").write_text(LC_NET)
    (tmp_path / "quirket.toml").write_text(
        '[board]\nname = "lc"\nnetlist = "b.net"\n\n[params]\nL1 = { rs = 0.4, cp = 1e-12 }\n'
        'C1 = { esl = 0.7e-9, esr = 0.05 }\n')
    v = run_verify_sparams(tmp_path / "quirket.toml", tmp_path, {
        "ports": "J1.1, J2.1", "reference": "ngspice", "f_start": "1e6", "f_stop": "300e6",
        "points": "50", "sweep": "dec", "tol_db": "0.001"})["summary"]
    assert v["pass"], v["rows"]
    assert v["points_judged"] > 100
    with pytest.raises(ValueError, match="f_start"):
        run_verify_sparams(tmp_path / "quirket.toml", tmp_path, {"ports": "J1.1, J2.1", "reference": "ngspice"})
