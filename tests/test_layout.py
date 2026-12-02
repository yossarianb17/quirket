"""M5 stage A: per-net copper graph (quirket.layout)."""

import math
from pathlib import Path

import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph, build_graphs

MINI = Path(__file__).parent / "fixtures" / "kicad_mini" / "mini.kicad_pcb"

# Two pads joined by a straight track, a branch that lands on its middle (T junction, not split
# in the file), a via to a rotated B.Cu pad and a thermal-relief pad whose centre sits in a hole of the fill.
SYNTH = """(kicad_pcb (version 20240108) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/A") (net 2 "GND")
  (footprint "x:pad" (layer "F.Cu") (at 0 0) (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "/A")))
  (footprint "x:pad" (layer "F.Cu") (at 10 0) (property "Reference" "U2")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "/A")))
  (footprint "x:pad" (layer "F.Cu") (at 5 4) (property "Reference" "U3")
    (pad "1" smd rect (at 0 0 90) (size 2 1) (layers "B.Cu") (net 1 "/A")))
  (footprint "x:tht" (layer "F.Cu") (at 20 20) (property "Reference" "J1")
    (pad "1" thru_hole circle (at 0 0) (size 2 2) (drill 1) (layers "*.Cu") (net 2 "GND")))
  (segment (start 0 0) (end 10 0) (width 0.2) (layer "F.Cu") (net 1))
  (segment (start 5 0) (end 5 2) (width 0.2) (layer "F.Cu") (net 1))
  (segment (start 5 2) (end 5 3.5) (width 0.2) (layer "B.Cu") (net 1))
  (via (at 5 2) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))
  (segment (start 5 3.5) (end 5 4.4) (width 0.2) (layer "B.Cu") (net 1))
  (zone (net 2) (net_name "GND") (layer "B.Cu")
    (filled_polygon (layer "B.Cu")
      (pts (xy 15 15) (xy 25 15) (xy 25 25) (xy 15 25) (xy 15 20.1) (xy 19 20.1) (xy 19 21)
           (xy 21 21) (xy 21 19) (xy 19 19) (xy 19 19.9) (xy 15 19.9))))
)
"""


@pytest.fixture
def synth(tmp_path):
    p = tmp_path / "synth.kicad_pcb"
    p.write_text(SYNTH)
    return read_pcb(p)


def test_mini_lengths_exact():
    g = build_graph(read_pcb(MINI), "/SIG")
    arc = 2.5 * math.pi  # half circle of radius 2.5 from (15, 20) to (20, 20)
    assert g.routed_length == pytest.approx(4.2 + arc, abs=1e-12)
    assert g.path_length("R1.2", "R2.1") == pytest.approx(4.2 + arc, abs=1e-12)
    assert len(g.components()) == 1


def test_zone_joins_pad_and_via():
    g = build_graph(read_pcb(MINI), "GND")
    assert len(g.components()) == 1
    assert {n.kind for n in g.nodes.values()} == {"pad", "via", "zone"}


def test_t_junction_is_split_and_via_joins_layers(synth):
    g = build_graph(synth, "/A")
    assert len(g.components()) == 1
    assert g.routed_length == pytest.approx(10 + 2 + 1.5 + 0.9)
    assert g.path_length("U1.1", "U2.1") == pytest.approx(10)
    # U1 to the T at x = 5 (5), up F.Cu to the via (2), down B.Cu (1.5) to y = 3.5, which is
    # already inside U3's pad (2 x 1 rotated by 90 degrees spans y 3 to 5); the last 0.9 mm is
    # copper on the pad and not on the path.
    assert g.path_length("U1.1", "U3.1") == pytest.approx(5 + 2 + 1.5)


def test_thermal_relief_pad_joins_fill(synth):
    g = build_graph(synth, "GND")
    assert len(g.components()) == 1
    assert len(g.links) == 1


def test_every_net_built(synth):
    assert set(build_graphs(synth)) == {"/A", "GND"}


def test_viewer_layout_summary():
    from quirket.viewer.data import layout_summary

    s = layout_summary(read_pcb(MINI))
    sig = s["nets"]["/SIG"]
    assert sig["routed"] == pytest.approx(4.2 + 2.5 * math.pi, abs=1e-3)
    assert sig["pins"] == [["R1.2", "R2.1", pytest.approx(4.2 + 2.5 * math.pi, abs=1e-3)]]
    assert s["pairs"] == []


VIA_IN_PAD = """(kicad_pcb (version 20240108) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/A")
  (footprint "x:pad" (layer "F.Cu") (at 0 0) (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (size 2 2) (layers "F.Cu") (net 1 "/A")))
  (footprint "x:pad" (layer "F.Cu") (at 6 0) (property "Reference" "U2")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "B.Cu") (net 1 "/A")))
  (via (at 0.3 0) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))
  (segment (start 0.3 0) (end 6 0) (width 0.2) (layer "B.Cu") (net 1))
)
"""


def test_via_in_pad_joins_the_pad(tmp_path):
    """A via inside a pad on a shared layer, with no track between them, joins the pad (the
    file has nothing else to join U1 to the rest of the net). Reference: geometry; the path is
    the B.Cu track from the via to its end at U2's centre, 6 - 0.3 = 5.7 mm, exact."""
    p = tmp_path / "vip.kicad_pcb"
    p.write_text(VIA_IN_PAD)
    g = build_graph(read_pcb(p), "/A")
    assert len(g.components()) == 1
    assert g.path_length("U1.1", "U2.1") == pytest.approx(5.7)
