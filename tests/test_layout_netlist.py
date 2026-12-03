"""M5 stage C: routed traces in the netlist (quirket.layout.netlist)."""

import itertools
import math
from pathlib import Path
from typing import ClassVar

import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph
from quirket.layout.netlist import LayoutOptions, extract
from quirket.layout.stackup import LineParams
from test_layout import SYNTH

MINI = Path(__file__).parent / "fixtures" / "kicad_mini"


def lp(z0, delay=6e-9):  # per metre: L = z0 * delay, C = delay / z0
    return LineParams(z0, 1.0, delay / z0, z0 * delay, 2.0, 0.0)


@pytest.fixture
def synth_graph(tmp_path):
    p = tmp_path / "synth.kicad_pcb"
    p.write_text(SYNTH)
    return build_graph(read_pcb(p), "/A")


def test_options_off_unless_nets_given():
    assert LayoutOptions.from_config(None) is None
    assert LayoutOptions.from_config({}) is None
    assert LayoutOptions.from_config({"nets": ["A"], "enabled": False}) is None
    with pytest.raises(ValueError, match="unknown keys"):
        LayoutOptions.from_config({"nets": "all", "cell_dly": 1})
    o = LayoutOptions.from_config({"nets": ["TX*_P", "SIG"]})
    assert o.select(["GND", "TX1_P", "TX1_N", "SIG", "+5V"], {"+5V"}) == ["TX1_P", "SIG"]
    o = LayoutOptions.from_config({"nets": "all"})
    assert o.select(["GND", "TX1_P", "+5V"], {"+5V"}) == ["TX1_P"]


def test_chain_through_via_is_one_section(synth_graph):
    pins = [("U1", "1"), ("U2", "1"), ("U3", "1")]
    m = extract(synth_graph, "A", pins, ("U2", "1"), lambda s: lp(50.0))
    assert m.pin_nodes == {("U1", "1"): "A@U1.1", ("U2", "1"): "A", ("U3", "1"): "A@U3.1"}
    lengths = sorted(round(s.length, 6) for s in m.sections)
    # T branch: 2 mm F.Cu, the via, 1.5 mm B.Cu; the last 0.9 mm lies inside U3's pad (pad copper)
    assert lengths == [3.5, 5.0, 5.0]
    branch = next(s for s in m.sections if round(s.length, 6) == 3.5)
    assert branch.segments == 2 and set(branch.layers) == {"F.Cu", "B.Cu"}
    assert branch.z0 == pytest.approx(50.0)
    assert branch.td == pytest.approx(3.5e-3 * 6e-9)
    assert branch.r == pytest.approx(3.5e-3 * 2.0)
    assert m.c_total == pytest.approx(13.5e-3 * 6e-9 / 50.0)
    assert not m.ties and not m.notes


def test_impedance_step_keeps_a_node(synth_graph):
    pins = [("U1", "1"), ("U2", "1"), ("U3", "1")]
    m = extract(synth_graph, "A", pins, ("U2", "1"),
                lambda s: lp(50.0 if s.layer == "F.Cu" else 70.0))
    assert sorted(round(s.length, 6) for s in m.sections) == [1.5, 2.0, 5.0, 5.0]


def test_pin_without_pad_joins_home(synth_graph):
    pins = [("U1", "1"), ("U2", "1"), ("U9", "1")]
    m = extract(synth_graph, "A", pins, ("U2", "1"), lambda s: lp(50.0))
    assert m.pin_nodes[("U9", "1")] == "A"
    assert any("U9.1 has no pad" in n for n in m.notes)
    assert m.pin_nodes[("U1", "1")] == "A@U1.1"


def test_project_with_layout(tmp_path):
    from quirket.project import load

    toml = tmp_path / "quirket.toml"
    toml.write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
""")
    p = load(toml)
    c = p.build()
    assert "trace:SIG" in c.blocks
    m = p.layout.models["SIG"]
    assert set(m.pin_nodes.values()) == {"SIG", "SIG@R2.1"}
    assert m.length == pytest.approx(4.2 + 2.5 * 3.141592653589793, rel=1e-9)
    assert 40 < m.sections[0].z0 < 200  # microstrip over the B.Cu ground pour
    # solved cross-sections are kept for the next run of this board
    assert (tmp_path / "runs" / "layout_lines.json").exists()
    assert len(p._line_cache(read_pcb(MINI / "mini.kicad_pcb"))) >= 1
    r = c.run(20e-9, record="all")
    assert r.v("SIG@R2.1").y[-1] == pytest.approx(5.0 * 2 / 3, rel=1e-3)
    assert r.v("SIG").y[-1] == pytest.approx(5.0 * 2 / 3, rel=1e-3)
    # power nets: +5V has one pad on this board (R1.1); the others join the supply node
    p.layout_override = {"nets": ["SIG"], "power": ["+5V"]}
    c3 = p.build()
    pm = p.layout.power["+5V"]
    assert "plane:+5V" in c3.blocks and pm.resistors == []
    assert set(pm.pin_nodes.values()) == {"+5V"}
    r3 = c3.run(20e-9, record="all")
    assert r3.v("SIG@R2.1").y[-1] == pytest.approx(5.0 * 2 / 3, rel=1e-3)
    import json

    d = json.loads(json.dumps(p.layout.to_dict()))
    assert set(d["nets"]) == {"SIG"} and set(d["power"]) == {"+5V"}
    assert d["nets"]["SIG"]["pin_nodes"] == {"R1.2": "SIG", "R2.1": "SIG@R2.1"}
    # off by default: the same project without [layout] keeps one SIG node
    p.layout_override = {}
    c2 = p.build()
    assert p.layout is None and "trace:SIG" not in c2.blocks


def test_section_paths_run_from_a_to_b(synth_graph):
    import json

    pins = [("U1", "1"), ("U2", "1"), ("U3", "1")]
    m = extract(synth_graph, "A", pins, ("U2", "1"), lambda s: lp(50.0))
    d = m.to_dict(cell_delay=5e-12)
    json.dumps(d)  # plain JSON
    for s, sd in zip(m.sections, d["sections"], strict=True):
        path = sd["segments"]
        assert sum(x["length_mm"] for x in path) == pytest.approx(s.length)
        for p, q in itertools.pairwise(path):
            assert (p["x2"], p["y2"]) == pytest.approx((q["x1"], q["y1"]))
        assert sd["nodes"][0] == s.a and sd["nodes"][-1] == s.b
        assert len(sd["nodes"]) - 1 == max(1, math.ceil(s.td / 5e-12))
    branch = next(sd for sd in d["sections"] if abs(sd["length_mm"] - 3.5) < 1e-9)
    ends = {branch["a"]: (branch["segments"][0]["x1"], branch["segments"][0]["y1"]),
            branch["b"]: (branch["segments"][-1]["x2"], branch["segments"][-1]["y2"])}
    assert ends["A@U3.1"][1] == pytest.approx(3.5)  # the U3 end, where the track enters its pad
    assert branch["segments"][0]["delay_s_per_m"] == pytest.approx(6e-9)


class FakeVias:
    """Stands in for quirket.layout.via.ViaModel on a board without a stackup."""

    class _V:
        drill = 0.3

    copper: ClassVar = [type("L", (), {"name": "F.Cu"})(), type("L", (), {"name": "B.Cu"})()]
    vias: ClassVar = [_V()]

    def barrel(self, i, a, b):
        return 1.6, 0.002, 1.2e-9

    def pad_capacitance(self, i, layers):
        return 0.4e-12


def test_via_becomes_barrel_section(synth_graph):
    pins = [("U1", "1"), ("U2", "1"), ("U3", "1")]
    m = extract(synth_graph, "A", pins, ("U2", "1"), lambda s: lp(50.0), vias=FakeVias())
    barrel = [s for s in m.sections if s.path and s.path[0].get("via")]
    assert len(barrel) == 1
    b = barrel[0]
    assert (b.r, b.l, b.c, b.length) == (0.002, 1.2e-9, 0.0, 1.6)
    assert b.path[0]["layers"] == ["F.Cu", "B.Cu"]
    assert sorted(c for _n, c in m.shunts) == [0.2e-12, 0.2e-12]
    # the branch is now F.Cu 2 mm, barrel, B.Cu 1.5 mm: three sections instead of one
    assert sorted(round(s.length, 6) for s in m.sections) == [1.5, 1.6, 2.0, 5.0, 5.0]


def test_via_closed_forms():
    from quirket.layout.via import via_capacitance, via_inductance

    # Johnson and Graham's worked examples (section 7.3): a 0.063 in via with a 0.016 in drill,
    # 1.2 nH; 0.028 in pad in a 0.050 in clearance, 0.063 in board, er 4.4, 0.5 pF
    assert via_inductance(0.063 * 25.4, 0.016 * 25.4) == pytest.approx(1.2e-9, rel=0.02)
    assert via_capacitance(0.063 * 25.4, 4.4, 0.028 * 25.4, 0.050 * 25.4) == pytest.approx(
        0.5e-12, rel=0.02)


def test_via_capacitance_field():
    """Axisymmetric field solve: converged in the mesh, more with a smaller clearance hole,
    and none without planes. (Gate G4c checks it against openEMS.)"""
    from quirket.layout.stackup import Layer, Stackup
    from quirket.layout.via import via_capacitance_field

    layers, z = [], 0.0
    for name, kind, t, er in (("F.Cu", "copper", 0.035, 1.0), ("d1", "dielectric", 0.2, 4.3),
                              ("In1.Cu", "copper", 0.035, 1.0), ("d2", "dielectric", 1.0, 4.3),
                              ("In2.Cu", "copper", 0.035, 1.0), ("d3", "dielectric", 0.2, 4.3),
                              ("B.Cu", "copper", 0.035, 1.0)):
        layers.append(Layer(name, kind, t, er, 0.0, z))
        z += t
    st = Stackup(layers)
    planes = {"In1.Cu": 1.0, "In2.Cu": 1.0}
    c1 = via_capacitance_field(st, 0.3, 0.6, planes, h=0.01)
    c2 = via_capacitance_field(st, 0.3, 0.6, planes, h=0.005)
    assert abs(c1 / c2 - 1) < 0.01
    assert 0.2e-12 < c2 < 0.6e-12
    assert via_capacitance_field(st, 0.3, 0.6, {"In1.Cu": 0.8, "In2.Cu": 0.8}) > c2
    assert via_capacitance_field(st, 0.3, 0.6, {}) == pytest.approx(0.0, abs=1e-18)


def test_board_copper_in_a_system_of_boards(tmp_path):
    """Two boards in a system, both with [layout] and the same net names: each board's copper
    stays on its own board's nodes (prefixed with the board's name), and each board gives
    what it gives alone. Reference: the same board run on its own; tolerance 1e-6 V."""
    import numpy as np

    from quirket.project import load

    proj = tmp_path / "mini"
    proj.mkdir()
    (proj / "quirket.toml").write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
power = ["+5V"]
""")
    (tmp_path / "quirket.toml").write_text(
        '[system]\nname = "two"\n\n[[board]]\nname = "a"\nproject = "mini"\n\n'
        '[[board]]\nname = "b"\nproject = "mini"\n\n[run]\nstop = 20e-9\n')
    sysm = load(tmp_path / "quirket.toml")
    c = sysm.build()
    c._elaborate()
    for el in c._elements:
        board = el.block.split("/")[0]
        nodes = list(el.nodes)
        assert all(n in ("GND", "0") or n.startswith(board + "/") for n in nodes), (el.name, nodes)
    r = c.run(20e-9, record="all")
    alone = load(proj).build().run(20e-9, record="all")
    want = alone.v("SIG@R2.1")
    for b in ("a", "b"):
        got = r.v(f"{b}/SIG@R2.1")
        assert np.max(np.abs(np.interp(want.t, got.t, got.y) - want.y)) < 1e-6
        assert got.y[-1] == pytest.approx(5.0 * 2 / 3, rel=1e-3)


def test_a_bench_drives_a_net_modelled_as_copper(tmp_path):
    """A bench drive on a net with copper goes on the net's home node, even when no part's pin
    sits there (here R1, whose pad is the home, is left out, as a connector would be). The
    drive reaches R2 through the trace. Reference: the drive's 1 V, tolerance 1e-4 V (the trace
    is still ringing down at 20 ns)."""
    from quirket.project import load

    (tmp_path / "quirket.toml").write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[blocks]
R1 = "skip"
[layout]
nets = ["SIG"]
[run]
bench = "b"
[bench.b.drive]
SIG = 1.0
""")
    p = load(tmp_path / "quirket.toml")
    c = p.build()
    assert p.copper_nodes()["SIG"] == "SIG" and "BENCH_SIG" in c.blocks
    r = c.run(20e-9, record="all")
    assert abs(r.v("SIG@R2.1").y[-1] - 1.0) < 1e-4


def test_rf_tests_on_linked_boards_with_copper(tmp_path):
    """S-parameter tests on a system of boards with copper: a port named board/NET goes on
    that board's copper node, the copper choice applies to every board, and each board gives
    what it gives alone. Reference: the single board's S11 at SIG, tolerance 1e-9; with copper
    off, R1 || R2 = 666.7 ohm against 50 ohm, tolerance 1e-9."""
    from types import SimpleNamespace as NS

    import numpy as np

    from quirket.app.runs import run_sparams
    from quirket.project import Project

    proj = tmp_path / "mini"
    proj.mkdir()
    (proj / "quirket.toml").write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
""")
    (tmp_path / "quirket.toml").write_text(
        '[system]\nname = "two"\n\n[[board]]\nname = "a"\nproject = "mini"\n\n'
        '[[board]]\nname = "b"\nproject = "mini"\n\n[run]\nstop = 20e-9\n')
    sweep = {"f_start": "1e8", "f_stop": "1e9", "points": "3"}

    def s11(path, port, **kw):
        out = tmp_path / f"o{abs(hash((str(path), port, str(kw))))}"
        out.mkdir()
        s = run_sparams(path, out, {"ports": port, **sweep, **kw})["summary"]
        return np.array(s["db"]["S11"])

    alone = s11(proj / "quirket.toml", "SIG")
    for b in ("a", "b"):
        assert np.max(np.abs(s11(tmp_path / "quirket.toml", f"{b}/SIG") - alone)) < 1e-9
    off = s11(tmp_path / "quirket.toml", "a/SIG", layout="off")
    r = 1e3 * 2e3 / 3e3
    assert np.max(np.abs(off - 20 * np.log10((r - 50) / (r + 50)))) < 1e-9
    # a link attaches at a connector's own pad node where the net's copper is modelled
    pr = NS(layout=NS(models={"N": NS(pin_nodes={("J1", "1"): "N@J1.1", ("U1", "2"): "N"})},
                      power={}))
    assert Project.pin_node(pr, "J1", "1", "N") == "N@J1.1"
    assert Project.pin_node(pr, "J1", "1", "OTHER") == "OTHER"


def test_power_copper_in_pieces():
    """A power net whose copper in the file comes in pieces (zones not filled, say): the
    resistance between pieces is infinite instead of a singular solve, and the pieces are
    counted, so the layout step leaves the net as one node with a reason. Reference: two
    1 ohm resistors in series, 2 ohm, exact."""
    import math

    from quirket.layout.plane import PowerModel

    pm = PowerModel("P", {("U1", "1"): "P", ("U2", "1"): "P@U2.1", ("U3", "1"): "P@U3.1",
                          ("TP1", "1"): "P@TP1.1"},
                    [("P", "X", 1.0), ("X", "P@U2.1", 1.0), ("P@U3.1", "P@TP1.1", 5.0)])
    assert pm.resistance("P", "P@U2.1") == 2.0
    assert pm.resistance("P", "P@U3.1") == math.inf
    assert pm.pieces() == 2
    assert PowerModel("Q", {("U1", "1"): "Q"}, []).pieces() == 1


def test_a_system_run_shows_every_board_on_one_timeline(tmp_path):
    """A system of two boards with copper, linked connector to connector: the run saves each
    board's copper under its name, and the viewer gives one view per board whose nodes are
    the run's (board/NODE, or the other board's where a link joined them), so both boards
    colour from the same values at the cursor and a linked net lights up on both.
    Reference: the run's own node names; exact."""
    import json

    from quirket.app.runs import layout_json
    from quirket.project import load
    from quirket.viewer.session import open_result

    proj = tmp_path / "mini"
    proj.mkdir()
    (proj / "quirket.toml").write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
""")
    (tmp_path / "quirket.toml").write_text(
        '[system]\nname = "two"\n\n[[board]]\nname = "a"\nproject = "mini"\n\n'
        '[[board]]\nname = "b"\nproject = "mini"\n\n[[link]]\nfrom = "a.J1"\nto = "b.J1"\n\n'
        '[run]\nstop = 5e-9\n')
    s = load(tmp_path / "quirket.toml")
    out = tmp_path / "runs" / "r1"
    out.mkdir(parents=True)
    s.run(save_to=out / "result.qres")
    lay = layout_json(s)
    assert sorted(lay["boards"]) == ["a", "b"] and "SIG" in lay["boards"]["b"]["nets"]
    (out / "layout.json").write_text(json.dumps(lay))

    d = open_result(out / "result.qres")
    info = d.info()
    assert [b["name"] for b in info["boards"]] == ["a", "b"]
    va, vb = d.sub("a"), d.sub("b")
    assert va.board_to_sim["/SIG"] == "a/SIG" and vb.board_to_sim["/SIG"] == "b/SIG"
    # the link: board b's RX_A is the run's a/RX_A (the mini PCB has no RX copper, so a stand-in)
    from types import SimpleNamespace as NS

    assert d._map_board(NS(nets={4: "/RX_A"}), "b/") == {"/RX_A": "a/RX_A"}
    vals = d.values(2e-9)["v"]
    for name, v in (("a", va), ("b", vb)):
        sec = v.routes()["nets"][f"{name}/SIG"]["sections"]
        assert all(n in vals for x in sec for n in x["nodes"])
        assert v.routes()["nets"][f"{name}/SIG"]["pin_nodes"]["R2.1"] == f"{name}/SIG@R2.1"
    assert vb.highlight("b/SIG")["pads"] == va.highlight("a/SIG")["pads"] != []
    with pytest.raises(ValueError, match="no board 'c'"):
        d.sub("c")
    # the page asks per board (?b=)
    import urllib.request

    from quirket import trust
    from quirket.viewer.server import serve

    srv, url = serve(d, open_browser=False, block=False)
    try:
        def get(p):
            return json.loads(urllib.request.urlopen(urllib.request.Request(
                url + p, headers={"X-Quirket-Key": trust.key()})).read())

        got = {b: get(f"api/routes?b={b}") for b in "ab"}
        assert set(got["a"]["nets"]) == {"a/SIG"} and set(got["b"]["nets"]) == {"b/SIG"}
        brd = get("api/board?b=b")
        assert brd["board_to_sim"]["/SIG"] == "b/SIG"
    finally:
        srv.shutdown()
