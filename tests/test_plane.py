"""M5 stage C: power-net DC resistance (quirket.layout.plane)."""

import math

import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph
from quirket.layout.plane import extract_power
from quirket.layout.stackup import RHO_CU, Stackup


def strip_board(ang: float, length=20.0, width=2.0, pad=2.0) -> str:
    """A copper strip on F.Cu turned by ``ang`` degrees, a square pad across each end."""
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))

    def at(x, y):
        return 5 + x * c - y * s, 5 + x * s + y * c

    w2 = width / 2
    pts = " ".join(f"(xy {at(x, y)[0]:.9f} {at(x, y)[1]:.9f})"
                   for x, y in ((0, -w2), (length, -w2), (length, w2), (0, w2)))
    fps = ""
    for ref, x in (("J1", pad / 2), ("J2", length - pad / 2)):
        px, py = at(x, 0)
        # KiCad angles turn counter-clockwise on screen (y down): the opposite sign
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


@pytest.mark.parametrize("ang", [0, 30, 45])
def test_strip_matches_rho_l_over_wt(tmp_path, ang):
    p = tmp_path / "strip.kicad_pcb"
    p.write_text(strip_board(ang))
    pcb = read_pcb(p)
    st, g = Stackup.from_pcb(pcb), build_graph(pcb, "P")
    m = extract_power(pcb, st, g, "P", [("J1", "1"), ("J2", "1")], ("J1", "1"), h=0.1)
    ref = RHO_CU * 16e-3 / (2e-3 * 35e-6)
    assert m.resistance("P", "P@J2.1") == pytest.approx(ref, rel=0.01)
    assert m.pin_nodes == {("J1", "1"): "P", ("J2", "1"): "P@J2.1"}
    assert len(m.resistors) == 1


def test_plane_map_is_linear_along_a_strip(tmp_path):
    from quirket.layout.plane import plane_map

    p = tmp_path / "strip.kicad_pcb"
    p.write_text(strip_board(0))
    pcb = read_pcb(p)
    st, g = Stackup.from_pcb(pcb), build_graph(pcb, "P")
    m = extract_power(pcb, st, g, "P", [("J1", "1"), ("J2", "1")], ("J1", "1"), h=0.1)
    out = plane_map(pcb, m, {"P": 1.0, "P@J2.1": 0.0}, h=0.25)
    assert out["layers"] == ["F.Cu"]
    cells = out["cells"]
    assert len(cells) == 80 * 8
    for x, _y, w, hh, v, li in cells:
        assert (w, hh, li) == (0.25, 0.25, 0)
        if 7.25 < x < 22.75:  # between the pads (the strip starts at x = 5): linear in x
            assert v == pytest.approx(1 - (x - 7) / 16, abs=0.01)
    again = plane_map(pcb, m, {"P": 2.0, "P@J2.1": 0.0}, h=0.25)  # cached factorisation
    assert again["cells"][300][4] == pytest.approx(2 * cells[300][4])
