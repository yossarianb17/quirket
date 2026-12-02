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


ZONES = """(kicad_pcb (version 20240108) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "+5V") (net 2 "GND")
  (zone (net 1) (net_name "+5V") (layer "B.Cu") (name "rail")
    (fill (thermal_gap 0.5) (thermal_bridge_width 0.5))
    (polygon (pts (xy 0 0) (xy 10 0) (xy 10 10) (xy 0 10))))
  (zone (net 2) (net_name "GND") (layers "F.Cu" "B.Cu")
    (fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))
    (polygon (pts (xy 20 0) (xy 30 0) (xy 30 10) (xy 20 10)))
    (filled_polygon (layer "F.Cu") (pts (xy 20 0) (xy 30 0) (xy 30 10) (xy 20 10))))
  (zone (net 2) (net_name "GND") (layer "F.Cu")
    (fill yes (thermal_gap 0.5))
    (polygon (pts (xy 40 0) (xy 41 0) (xy 41 1) (xy 40 1))))
  (zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (name "no copper")
    (keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed))
    (fill (thermal_gap 0.5))
    (polygon (pts (xy 50 0) (xy 60 0) (xy 60 10) (xy 50 10))))
)
"""


def test_zones_the_file_has_not_filled_are_listed(tmp_path):
    """A zone with an outline, no fill in the file and no ``fill yes`` is unfilled; a filled
    zone, a zone KiCad filled to nothing (``fill yes``, too small for copper) and a keepout
    are not. Reference: the file; exact."""
    p = tmp_path / "zones.kicad_pcb"
    p.write_text(ZONES)
    b = read_pcb(p)
    assert [(z.net, z.layers, z.name) for z in b.unfilled] == [("+5V", ["B.Cu"], "rail")]
    assert [(z.net, z.layer) for z in b.zones] == [("GND", "F.Cu")]

    from quirket.app.model import unfilled_zones
    from quirket.layout.netlist import LayoutReport, _why_pieces

    assert unfilled_zones(p) == [{"net": "+5V", "layers": ["B.Cu"], "name": "rail"}]
    assert "1 zone(s) of this net on B.Cu are not filled" in _why_pieces(b, "+5V")
    assert _why_pieces(b, "GND").startswith("the file does not route it fully")
    rep = LayoutReport(unfilled=b.unfilled, skipped={"+5V": "its copper ... comes in 2 pieces ..."})
    w = rep.warnings()
    assert len(w) == 2 and w[0].startswith("zone rail of +5V on B.Cu is not filled")
    assert rep.to_dict()["unfilled_zones"] == [{"net": "+5V", "layers": ["B.Cu"], "name": "rail"}]

    from quirket.app.report import _copper

    html = _copper({"summary": {"copper_warnings": w}})
    assert "incomplete" in html and "zone rail of +5V" in html
    assert _copper({"summary": {}}) == ""


CROSSING = """(kicad_pcb (version 20241229) (generator pcbnew)
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "+5V")
  (footprint "x:pad" (layer "F.Cu") (at 0 0) (property "Reference" "J1")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "+5V")))
  (footprint "x:pad" (layer "F.Cu") (at 4 0.05) (property "Reference" "C1")
    (pad "1" smd rect (at 0 0) (size 0.6 0.6) (layers "F.Cu") (net 1 "+5V")))
  (footprint "x:pad" (layer "F.Cu") (at 7 3) (property "Reference" "C2")
    (pad "1" smd rect (at 0 0) (size 0.6 0.6) (layers "B.Cu") (net 1 "+5V")))
  (footprint "x:pad" (layer "F.Cu") (at 10 0) (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "+5V")))
  (via (at 7 0) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))
  (segment (start 0 0) (end 10 0) (width 0.4) (layer "F.Cu") (net 1))
  (segment (start 7 0) (end 7 3) (width 0.4) (layer "B.Cu") (net 1))
)
"""


def test_a_track_joins_the_pads_and_vias_it_runs_across(tmp_path):
    """One straight track from J1 to U1 runs across C1's pad (centre 0.05 mm off the track) and
    over a via, with no track end at either: KiCad counts both as connected, and so does the
    graph. Reference: geometry; paths along the track, exact."""
    p = tmp_path / "crossing.kicad_pcb"
    p.write_text(CROSSING)
    g = build_graph(read_pcb(p), "+5V")
    assert len(g.components()) == 1
    assert g.routed_length == pytest.approx(10 + 3)
    assert g.path_length("J1.1", "C1.1") == pytest.approx(4)
    assert g.path_length("J1.1", "C2.1") == pytest.approx(7 + 3)
    assert g.path_length("J1.1", "U1.1") == pytest.approx(10)


def test_rev_c_copper_joins_every_net_as_kicad_does():
    """Reference: KiCad's netlist of rev C (its DRC reports 0 unconnected items); every net's
    pads are one copper piece in the graph and every pad is on its netlist net, exact."""
    from quirket.io.kicad import read_netlist
    from quirket.layout import check_connectivity

    root = Path(__file__).parents[1] / "boards" / "rs422_uart_revC" / "kicad"
    r = check_connectivity(read_pcb(root / "rs422_uart.kicad_pcb"),
                           read_netlist(root / "build" / "rs422_uart.net"))
    assert r["checked"] == 52 and r["split"] == {} and r["wrong_net"] == []


def test_connectivity_check_finds_a_split_net(tmp_path):
    """A net whose pads the copper does not join is reported with its piece count."""
    from types import SimpleNamespace as NS

    from quirket.layout import check_connectivity

    p = tmp_path / "vip.kicad_pcb"
    p.write_text(VIA_IN_PAD.replace('(via (at 0.3 0)', '(via (at 3 0)'))
    r = check_connectivity(read_pcb(p), NS(nets={"/A": [("U1", "1"), ("U2", "1"), ("R9", "1")]}))
    assert r["split"] == {"/A": 2} and r["no_pad"] == [("R9", "1")]


def test_a_crossed_pad_adds_its_excess_capacitance(tmp_path):
    """C1's 0.6 mm square pad sits on a 0.4 mm track: the pad adds (C'(0.6) - C'(0.4)) x 0.6 mm
    at its node; a track that ends in a pad adds nothing. Reference: a stand-in line whose C'
    is 100 pF/m per mm of width, so 100e-12 x 0.2 x 0.6e-3 = 12 fF; exact. A pad rotated 45
    degrees is crossed along its diagonal (chord 0.6 x sqrt 2)."""
    from types import SimpleNamespace as NS

    from quirket.layout.netlist import _chord, crossed_pad_shunts

    p = tmp_path / "crossing.kicad_pcb"
    p.write_text(CROSSING)
    pcb = read_pcb(p)
    sh = crossed_pad_shunts(build_graph(pcb, "+5V"), pcb, lambda sg: NS(c=100e-12 * sg.width))
    assert len(sh) == 1 and sh[0][:2] == ("C1", "1")
    assert sh[0][2] == pytest.approx(100e-12 * 0.2 * 0.6e-3, rel=1e-12)
    q = next(x for x in pcb.footprints["C1"].pads)
    q.angle = 45.0
    assert _chord(q, 1.0, 0.0) == pytest.approx(0.6 * math.sqrt(2))
