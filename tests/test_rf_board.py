"""M6 stage D: RF lines from a board's copper (quirket.rf.board)."""

import numpy as np
import pytest

from quirket.io.kicad import Component, Netlist, Rule, build_circuit
from quirket.io.kicad_pcb import read_pcb
from quirket.layout.netlist import LayoutOptions, apply_layout, split_netlist
from quirket.layout.stackup import Stackup
from quirket.rf.blocks import RFLoad, RFSource
from quirket.rf.board import SolvedLine, distribute
from quirket.rf.lines import Microstrip

# A 0.36 mm microstrip (about 50 ohm) on 0.2 mm FR4 over a ground pour, 40 mm in two straight
# pieces, connector pads at both ends.
BOARD = """(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 0.2) (epsilon_r 4.3) (loss_tangent 0.02))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/RF") (net 2 "GND")
  (footprint "x" (layer "F.Cu") (at 5 10) (property "Reference" "J1")
    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu") (net 1 "/RF")))
  (footprint "x" (layer "F.Cu") (at 45 10) (property "Reference" "J2")
    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu") (net 1 "/RF")))
  (segment (start 5 10) (end 25 10) (width 0.36) (layer "F.Cu") (net 1))
  (segment (start 25 10) (end 45 10) (width 0.36) (layer "F.Cu") (net 1))
  (zone (net 2) (net_name "GND") (layer "B.Cu")
    (filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 50 0) (xy 50 20) (xy 0 20))))
)
"""


@pytest.fixture
def pcb(tmp_path):
    p = tmp_path / "line.kicad_pcb"
    p.write_text(BOARD)
    return read_pcb(p)


def line_circuit(pcb, rf_lines=True):
    comps = {"J1": Component("J1", "src", pins={"1": "/RF"}),
             "J2": Component("J2", "load", pins={"1": "/RF"})}
    nl = Netlist("line", comps, {"/RF": [("J1", "1"), ("J2", "1")]})
    rule = Rule("rf", lambda c: True,
                lambda c, pins: [RFSource(c.ref, out=pins["1"], f=1e9, p_dbm=0.0)
                                 if c.ref == "J1" else RFLoad(c.ref, inp=pins["1"])])
    c, rows = build_circuit(split_netlist(nl, {"RF"}), [rule])
    rep = apply_layout(c, rows, nl, pcb, ["RF"], LayoutOptions(nets="all"))
    done = distribute(c, rep, pcb) if rf_lines else []
    return c, rep, done


def test_solved_line_matches_closed_form_without_mask():
    ms = Microstrip(0.36e-3, 0.2e-3, 4.3, 35e-6, 0.02)
    z, e = ms.static()
    sl = SolvedLine(float(z), float(e), "microstrip", 0.36e-3, 0.2e-3, 4.3, 35e-6, 0.02)
    f = np.array([1e8, 3e9, 10e9])
    assert np.allclose(sl.eps_eff(f), ms.eps_eff(f), rtol=1e-9)
    assert np.allclose(sl.z0(f), ms.z0(f), rtol=1e-9)
    assert np.allclose(sl.gamma(f), ms.gamma(f), rtol=1e-6)
    st = SolvedLine(50.0, 4.3, "stripline", 0.2e-3, 0.3e-3, 4.3)
    assert np.allclose(st.eps_eff(f), 4.3) and np.allclose(st.z0(f), 50.0)


def test_board_net_becomes_distributed_lines(pcb):
    c, _rep, done = line_circuit(pcb)
    assert done == ["RF"]
    assert "rftrace:RF" in c.blocks and "trace:RF" not in c.blocks
    f = np.linspace(0.1e9, 10e9, 41)
    s = c.run(1e-8, rf_points=3).rf.snapshot(0.0, f)  # ports: the source and the load
    # reference: one straight 40 mm line of the solved cross-section
    from quirket.layout.graph import build_graph
    from quirket.rf.board import line_for

    seg = build_graph(pcb, "/RF").segments[0]
    ln = line_for(pcb, Stackup.from_pcb(pcb), seg)
    ref = ln.network(f, 40e-3)
    assert np.max(np.abs(s.s[:, 1, 0] - ref.s[:, 1, 0])) < 1e-6
    # field-solved quasi-static values near the closed form (no mask, no fill on this board)
    z, e = Microstrip(0.36e-3, 0.2e-3, 4.3, 35e-6).static()
    assert ln.z_s == pytest.approx(float(z), rel=0.02)
    assert ln.e0 == pytest.approx(float(e), rel=0.02)


def test_lumped_cells_differ_at_high_frequency(pcb):
    c, _rep, _ = line_circuit(pcb, rf_lines=False)
    c2, _rep2, _ = line_circuit(pcb)
    f = np.array([0.1e9, 10e9])
    lump = c.run(1e-8, rf_points=3).rf.snapshot(0.0, f).s[:, 1, 0]
    dist = c2.run(1e-8, rf_points=3).rf.snapshot(0.0, f).s[:, 1, 0]
    assert abs(lump[0] - dist[0]) < 0.05  # agree low
    assert abs(np.angle(lump[1] / dist[1])) > 0.01 or abs(abs(lump[1]) - abs(dist[1])) > 0.01
