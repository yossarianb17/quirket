"""M5 stage D: coupled traces (quirket.layout.coupling and the coupled cells)."""

import numpy as np
import pytest

from quirket.blocks import Resistor
from quirket.core.block import Block
from quirket.io.kicad import Component, Netlist, Rule, build_circuit
from quirket.io.kicad_pcb import read_pcb
from quirket.layout import build_graph
from quirket.layout.coupling import cluster_params, find_couplings
from quirket.layout.netlist import LayoutOptions, apply_layout, split_netlist
from quirket.layout.stackup import Stackup
from quirket.layout.xsection import Geometry, Rect, cohn_coupled_z0, solve_matrix

# Two nets side by side for 25 mm, 0.2 mm wide, 0.2 mm apart, over a ground pour on B.Cu;
# net B is routed in two pieces, so A is cut at the joint in B.
PAIR = """(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 0.2) (epsilon_r 4.3))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/A") (net 2 "/B") (net 3 "GND")
  (footprint "x" (layer "F.Cu") (at 5 10) (property "Reference" "U1")
    (pad "1" smd rect (at 0 0) (size 0.5 0.3) (layers "F.Cu") (net 1 "/A"))
    (pad "2" smd rect (at 0 0.4) (size 0.5 0.3) (layers "F.Cu") (net 2 "/B")))
  (footprint "x" (layer "F.Cu") (at 30 10) (property "Reference" "U2")
    (pad "1" smd rect (at 0 0) (size 0.5 0.3) (layers "F.Cu") (net 1 "/A"))
    (pad "2" smd rect (at 0 0.4) (size 0.5 0.3) (layers "F.Cu") (net 2 "/B")))
  (segment (start 5 10) (end 30 10) (width 0.2) (layer "F.Cu") (net 1))
  (segment (start 5 10.4) (end 15 10.4) (width 0.2) (layer "F.Cu") (net 2))
  (segment (start 15 10.4) (end 30 10.4) (width 0.2) (layer "F.Cu") (net 2))
  (zone (net 3) (net_name "GND") (layer "B.Cu")
    (filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 40 0) (xy 40 20) (xy 0 20))))
)
"""


@pytest.fixture
def pair_pcb(tmp_path):
    p = tmp_path / "pair.kicad_pcb"
    p.write_text(PAIR)
    return read_pcb(p)


def test_cohn_coupled_stripline():
    for w, s in ((0.5, 0.2), (1.0, 0.5)):
        b = 1.0
        side = w + s / 2 + 6 * b
        rects = [Rect((-s / 2 - w) * 1e-3, b / 2 * 1e-3, -s / 2 * 1e-3, b / 2 * 1e-3, 1.0),
                 Rect(s / 2 * 1e-3, b / 2 * 1e-3, (s / 2 + w) * 1e-3, b / 2 * 1e-3, 1.0)]
        geo = Geometry(-side * 1e-3, side * 1e-3, 0, b * 1e-3, [(0, b * 1e-3, 4.0)], rects,
                       ground_bottom=True, ground_top=True)
        m = solve_matrix(geo, min(w, s) * 1e-6, b * 1e-3 / 20, 1.15).modes()
        ref = cohn_coupled_z0(w, s, b, 4.0)
        for mode in ("even", "odd"):
            assert m[mode]["z0"] == pytest.approx(ref[mode], rel=0.01)


def test_find_couplings_cuts_to_match(pair_pcb):
    st = Stackup.from_pcb(pair_pcb)
    gs = {"A": build_graph(pair_pcb, "/A"), "B": build_graph(pair_pcb, "/B")}
    cls = find_couplings(gs, lambda layer: 0.6)
    assert sorted(c.length for c in cls) == pytest.approx([10.0, 15.0])
    assert sorted(s.length for s in gs["A"].segments) == pytest.approx([10.0, 15.0])
    for c in cls:
        cluster_params(pair_pcb, st, c)
        assert set(c.nets) == {"A", "B"}
        assert 0.05 < c.k_c() < 0.5 and 0.05 < c.k_l() < 0.5
        m = c.params.modes()
        assert m["odd"]["z0"] < m["even"]["z0"]
    far = {"A": build_graph(pair_pcb, "/A"), "B": build_graph(pair_pcb, "/B")}
    assert find_couplings(far, lambda layer: 0.1) == []  # the 0.2 mm gap is too wide


class Drive(Block):
    def __init__(self, name, node, rise=0.5e-9):
        super().__init__(name)
        self.node, self.rise = node, rise

    def build(self, b):
        b.vsource("drv", "GND", [(0, 0), (1e-9, 0), (1e-9 + self.rise, 1.0)], name="V")
        b.resistor("drv", self.node, 50.0, name="RS")


def pair_circuit(pcb, coupling=True):
    comps = {r: Component(r, "load", pins={"1": "/A", "2": "/B"}) for r in ("U1", "U2")}
    nl = Netlist("pair", comps, {"/A": [("U1", "1"), ("U2", "1")],
                                 "/B": [("U1", "2"), ("U2", "2")]})
    rule = Rule("loads", lambda c: True,
                lambda c, pins: [Resistor(f"{c.ref}.{p}", a=n, b="GND", r=50.0)
                                 for p, n in pins.items()])
    c, rows = build_circuit(split_netlist(nl, {"A", "B"}), [rule])
    opts = LayoutOptions(nets="all", coupling=coupling, couple_gap=0.6)
    rep = apply_layout(c, rows, nl, pcb, ["A", "B"], opts)
    c.add(Drive("drive", rep.models["A"].pin_nodes[("U1", "1")]))
    return c, rep


def test_coupled_cells_give_crosstalk(pair_pcb):
    c, rep = pair_circuit(pair_pcb)
    assert len(rep.clusters) == 2 and any(n.startswith("couple:") for n in c.blocks)
    d = rep.to_dict()
    assert len(d["coupling"]) == 2 and d["coupling"][0]["k_l"] > 0
    r = c.run(6e-9, reltol=1e-6, record="all")
    near = rep.models["B"].pin_nodes[("U1", "2")]
    far = rep.models["B"].pin_nodes[("U2", "2")]
    assert np.max(np.abs(r.v(near).y)) > 0.01  # backward crosstalk
    assert np.max(np.abs(r.v(far).y)) > 0.01  # forward crosstalk (inhomogeneous microstrip)
    c0, _rep0 = pair_circuit(pair_pcb, coupling=False)
    r0 = c0.run(6e-9, reltol=1e-6, record="all")
    assert np.max(np.abs(r0.v(near).y)) < 1e-6


def test_coupled_cells_match_ngspice(pair_pcb):
    from quirket.compare import tube_error
    from quirket.io import ngspice

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    c, rep = pair_circuit(pair_pcb)
    r = c.run(6e-9, reltol=1e-6, record="all")
    nodes = [rep.models[n].pin_nodes[p] for n, p in (("A", ("U2", "1")), ("B", ("U1", "2")),
                                                     ("B", ("U2", "2")))]
    ref = ngspice.run(c.spice(stop=6e-9, options="reltol=1e-6", maxstep=5e-12, save=nodes))
    for n in nodes:
        key = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in n).lower()
        pp = ref[key].max - ref[key].min
        assert tube_error(r.v(n), ref[key], 50e-12) < 0.01 * max(pp, 0.05)
