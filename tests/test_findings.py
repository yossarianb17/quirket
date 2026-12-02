"""M5 stage D: return-path findings (quirket.layout.findings)."""

import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph
from quirket.layout.findings import find_return_paths


def board(slot=False, stitch=None):
    """4 layers: S on F.Cu from x=2 to 20, via at 20, B.Cu from 20 to 38. GND fills In1 and In2.

    ``slot``: a 1 mm wide gap across In1 at x = 10. ``stitch``: x of a GND via near the signal
    via (None: none).
    """
    if slot:
        in1 = ('(filled_polygon (layer "In1.Cu") (pts (xy 0 0) (xy 9.5 0) (xy 9.5 20) (xy 0 20)))'
               ' (filled_polygon (layer "In1.Cu") (pts (xy 10.5 0) (xy 40 0) (xy 40 20) '
               '(xy 10.5 20)))')
    else:
        in1 = '(filled_polygon (layer "In1.Cu") (pts (xy 0 0) (xy 40 0) (xy 40 20) (xy 0 20)))'
    hole = "(xy 19.5 9.5) (xy 20.5 9.5) (xy 20.5 10.5) (xy 19.5 10.5)"
    stitch_via = (f'(via (at {stitch} 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 2))'
                  if stitch is not None else "")
    return f"""(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup
      (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "prepreg") (thickness 0.2) (epsilon_r 4.3))
      (layer "In1.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 2" (type "core") (thickness 1.0) (epsilon_r 4.5))
      (layer "In2.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 3" (type "prepreg") (thickness 0.2) (epsilon_r 4.3))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (1 "In1.Cu" signal) (2 "In2.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/S") (net 2 "GND")
  (footprint "x" (layer "F.Cu") (at 2 10) (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu") (net 1 "/S")))
  (footprint "x" (layer "B.Cu") (at 38 10) (property "Reference" "U2")
    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "B.Cu") (net 1 "/S")))
  (segment (start 2 10) (end 20 10) (width 0.2) (layer "F.Cu") (net 1))
  (via (at 20 10) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1))
  (segment (start 20 10) (end 38 10) (width 0.2) (layer "B.Cu") (net 1))
  {stitch_via}
  (zone (net 2) (net_name "GND") (layer "In1.Cu") {in1})
  (zone (net 2) (net_name "GND") (layer "In2.Cu")
    (filled_polygon (layer "In2.Cu") (pts (xy 0 0) (xy 40 0) (xy 40 20) (xy 0 20) (xy 0 10.5)
      {hole} (xy 19.5 10.5) (xy 0 10.5))))
)
"""


def run(tmp_path, **kw):
    p = tmp_path / "b.kicad_pcb"
    p.write_text(board(**kw))
    pcb = read_pcb(p)
    return find_return_paths(pcb, build_graph(pcb, "/S"))


def test_unstitched_layer_change_is_found(tmp_path):
    f = run(tmp_path)
    assert [x.kind for x in f] == ["ref_change_no_stitch"]
    assert (f[0].x, f[0].y) == (20, 10)
    assert "In1.Cu (GND)" in f[0].text and "In2.Cu (GND)" in f[0].text


def test_stitching_via_clears_it(tmp_path):
    assert run(tmp_path, stitch=20.8) == []
    assert [x.kind for x in run(tmp_path, stitch=23.0)] == ["ref_change_no_stitch"]


def test_slot_under_trace_is_a_plane_gap(tmp_path):
    f = [x for x in run(tmp_path, slot=True, stitch=20.8) if x.kind == "plane_gap"]
    assert len(f) == 1
    assert f[0].x == pytest.approx(10.0, abs=0.3) and f[0].layer == "F.Cu"
    assert 0.5 <= f[0].length_mm <= 1.5
