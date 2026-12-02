"""M5 stage B: 2D cross-section solver against exact and published results (gate G2a, G2b)."""

import pytest

from quirket.layout.stackup import CrossSection, Stackup, cross_section, geometry, line_params
from quirket.layout.xsection import cohn_stripline_z0, microstrip, stripline
from quirket.rf.lines import Microstrip


@pytest.mark.parametrize("w", [0.2e-3, 0.5e-3, 1.5e-3])
def test_centred_stripline_matches_cohn(w):
    b, er = 1e-3, 4.2
    r = stripline(w, b, er)
    assert r.z0 == pytest.approx(cohn_stripline_z0(w, b, er), rel=0.005)
    assert r.eps_eff == pytest.approx(er, rel=1e-9)  # homogeneous: exact


@pytest.mark.parametrize(("w", "h"), [(0.3e-3, 0.23e-3), (1e-3, 0.5e-3), (3e-3, 1e-3)])
def test_microstrip_matches_hammerstad_jensen(w, h):
    r = microstrip(w, h, 4.2)
    z, e = Microstrip(w, h, 4.2).static()
    assert r.z0 == pytest.approx(z, rel=0.01)
    assert r.eps_eff == pytest.approx(e, rel=0.01)


def test_stackup_and_cross_section_from_board():
    from pathlib import Path

    from quirket.io.kicad_pcb import read_pcb
    from quirket.layout import build_graph

    pcb = read_pcb(Path(__file__).parent / "fixtures" / "kicad_mini" / "mini.kicad_pcb")
    st = Stackup.from_pcb(pcb)
    assert [x.kind for x in st.layers] == ["copper", "dielectric", "copper"]
    assert st.thickness == pytest.approx(1.58)
    seg = build_graph(pcb, "/SIG").segments[0]  # F.Cu, over the B.Cu GND fill
    xs = cross_section(pcb, st, seg)
    assert (xs.kind, xs.plane_below) == ("microstrip", "B.Cu")
    lp = line_params(st, xs)
    z, e = Microstrip(0.25e-3, 1.51e-3, 4.5, t=0.035e-3).static()
    assert lp.z0 == pytest.approx(z, rel=0.02)
    assert lp.eps_eff == pytest.approx(e, rel=0.02)
    assert lp.r_dc == pytest.approx(1.72e-8 / (0.25e-3 * 0.035e-3))


def test_coplanar_fill_lowers_z0():
    st = Stackup.from_pcb(type("P", (), {"stackup": [
        {"name": "F.Cu", "type": "copper", "thickness": 0.035},
        {"name": "d", "type": "prepreg", "thickness": 0.2, "epsilon_r": 4.2},
        {"name": "B.Cu", "type": "copper", "thickness": 0.035}]})())
    bare = line_params(st, CrossSection("F.Cu", 0.2, "microstrip", None, "B.Cu", None, None))
    cpw = line_params(st, CrossSection("F.Cu", 0.2, "microstrip", None, "B.Cu", 0.15, 0.15))
    assert cpw.z0 < 0.92 * bare.z0
    assert geometry(st, CrossSection("F.Cu", 0.2, "microstrip", None, "B.Cu", 0.15, None))
