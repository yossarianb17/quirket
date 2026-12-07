"""Where a board's stackup comes from (issue #66): a board file with no stackup gets KiCad's
default and a warning instead of failing deep in the layout code; a project can give the
stackup the fab confirmed in a file (``[layout] stackup``); a track on a layer the stackup
lacks is a clear error.
Decision: vault/Milestones/M5-layout/Decisions/Layout - stackup source.md."""

import re
import shutil
from pathlib import Path

import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout.graph import build_graph
from quirket.layout.stackup import (
    Stackup,
    cross_section,
    default_stackup,
    read_stackup_file,
)

MINI = Path(__file__).parent / "fixtures" / "kicad_mini" / "mini.kicad_pcb"

NET = """(export (version "E")
  (components (comp (ref "R1") (value "1k")) (comp (ref "R2") (value "2k")))
  (nets
    (net (code "1") (name "/SIG") (node (ref "R1") (pin "2")) (node (ref "R2") (pin "1")))
    (net (code "2") (name "GND") (node (ref "R2") (pin "2")))
    (net (code "3") (name "+5V") (node (ref "R1") (pin "1")))))
"""

STACKUP = """
[[layer]]
name = "F.Mask"
type = "mask"
t = 0.02
er = 3.8
[[layer]]
name = "F.Cu"
type = "copper"
t = 0.035
[[layer]]
name = "core"
type = "dielectric"
t = 0.2
er = 4.2
tan_d = 0.015
[[layer]]
name = "B.Cu"
type = "copper"
t = 0.035
"""


def _bare(tmp_path, text=None) -> Path:
    """The mini board with its (stackup ...) taken out."""
    src = MINI.read_text() if text is None else text
    out = tmp_path / "bare.kicad_pcb"
    out.write_text(re.sub(r"\(stackup.*?\n    \)\n", "", src, flags=re.DOTALL))
    return out


def test_no_stackup_gets_kicad_s_default(tmp_path):
    pcb = read_pcb(_bare(tmp_path))
    assert pcb.stackup == [] and pcb.thickness == 1.6
    st = Stackup.from_pcb(pcb)
    assert [x.kind for x in st.layers] == ["mask", "copper", "dielectric", "copper", "mask"]
    assert st.copper_names() == ["F.Cu", "B.Cu"]
    diel = st.layers[2]
    assert diel.t == pytest.approx(1.6 - 2 * 0.035) and diel.er == 4.5 and diel.tan_d == 0.02
    assert "no stackup in the board file" in st.note and "[layout] stackup" in st.note
    seg = build_graph(pcb, "/SIG").segments[0]
    xs = cross_section(pcb, st, seg)  # was: ValueError: 'F.Cu' is not in list
    assert xs.kind == "microstrip" and xs.plane_below == "B.Cu"


def test_default_for_more_layers_and_thickness():
    rows = default_stackup(["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"], 1.0)
    diel = [r for r in rows if r["type"] in ("core", "prepreg")]
    assert len(diel) == 3 and diel[0]["thickness"] == pytest.approx((1.0 - 4 * 0.035) / 3)
    with pytest.raises(ValueError, match="cannot hold"):
        default_stackup(["F.Cu", "B.Cu"], 0.05)


def test_stackup_file(tmp_path):
    (tmp_path / "s.toml").write_text(STACKUP)
    rows = read_stackup_file(tmp_path / "s.toml")
    pcb = read_pcb(MINI)
    pcb.stackup, pcb.stackup_source = rows, "s.toml"
    st = Stackup.from_pcb(pcb)
    assert [(x.name, x.t, x.er) for x in st.layers] == [
        ("F.Mask", 0.02, 3.8), ("F.Cu", 0.035, 1.0), ("core", 0.2, 4.2), ("B.Cu", 0.035, 1.0)]
    assert st.layers[2].tan_d == 0.015 and st.note == "stackup from s.toml"


@pytest.mark.parametrize(("text", "match"), [
    ("", "give the layers"),
    ('[[layer]]\nname = "x"\ntype = "core"\nt = 1\n', "type = copper, dielectric or mask"),
    ('[[layer]]\nname = "x"\ntype = "dielectric"\nt = 0\n', "t must be > 0"),
    ('[[layer]]\nname = "x"\ntype = "dielectric"\nt = 1\nmu = 2\n', "unknown keys"),
    ('[[layer]]\nname = "x"\ntype = "dielectric"\nt = 1\n', "no copper layer"),
])
def test_bad_stackup_files(tmp_path, text, match):
    (tmp_path / "s.toml").write_text(text)
    with pytest.raises(ValueError, match=match):
        read_stackup_file(tmp_path / "s.toml")


def test_a_layer_the_stackup_lacks_is_a_clear_error(tmp_path):
    (tmp_path / "s.toml").write_text('[[layer]]\nname = "B.Cu"\ntype = "copper"\nt = 0.035\n')
    pcb = read_pcb(MINI)
    pcb.stackup, pcb.stackup_source = read_stackup_file(tmp_path / "s.toml"), "s.toml"
    st = Stackup.from_pcb(pcb)
    seg = build_graph(pcb, "/SIG").segments[0]
    with pytest.raises(ValueError, match=r"track on F\.Cu .*its copper: B\.Cu"):
        cross_section(pcb, st, seg)


def _project(tmp_path, pcb: Path, layout: str):
    root = tmp_path / "p"
    root.mkdir(parents=True)
    shutil.copy(pcb, root / "b.kicad_pcb")
    (root / "b.net").write_text(NET)
    (root / "quirket.toml").write_text(f"""
[board]
name = "mini"
netlist = "b.net"
pcb = "b.kicad_pcb"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
{layout}
[run]
stop = 1e-8
""")
    from quirket.project import load

    return root, load(root / "quirket.toml")


def test_project_on_a_board_with_no_stackup_runs_and_warns(tmp_path):
    from quirket.app.runs import copper_warnings

    _root, pr = _project(tmp_path, _bare(tmp_path), "")
    pr.build()
    assert any("no stackup in the board file" in w for w in copper_warnings(pr))
    assert "SIG" in pr.layout.models


def test_project_stackup_file_is_used(tmp_path):
    root, pr = _project(tmp_path, MINI, 'stackup = "fab.toml"')
    (root / "fab.toml").write_text(STACKUP)
    pr.build()
    z_fab = pr.layout.models["SIG"].sections[0].z0
    _root2, pr2 = _project(tmp_path / "x", MINI, "")
    pr2.build()
    z_file = pr2.layout.models["SIG"].sections[0].z0
    # 0.2 mm under the trace instead of the board file's 1.51 mm: a much lower impedance
    assert z_fab < 0.6 * z_file
    assert not any("stackup" in w for w in pr.layout.warnings())
