"""M5 stage C: routed traces in the netlist (quirket.layout.netlist)."""

from pathlib import Path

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
    # off by default: the same project without [layout] keeps one SIG node
    p.layout_override = {}
    c2 = p.build()
    assert p.layout is None and "trace:SIG" not in c2.blocks
