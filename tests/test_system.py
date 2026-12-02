"""Systems of boards (M7 stage A): [[board]] / [[link]] tables, prefixes, links, hierarchy."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from quirket.blocks import Resistor, VSource
from quirket.system import System

HERE = Path(__file__).resolve().parent


def source_board(c, volts=1.0, r=50.0):
    """A 1 V source behind 50 ohm on connector P pin 1."""
    c.add(VSource("V", p="SRC", n="GND", dc=volts))
    c.add(Resistor("RS", "SRC", "OUT", r))
    return {"P": {"1": "OUT", "2": "GND"}}


def load_board(c, r=50.0):
    c.add(Resistor("RL", "IN", "GND", r))
    return {"P": {"1": "IN", "2": "GND"}}


def make(tmp_path, links, boards=None, run=None):
    cfg = {"system": {"name": "toy"},
           "board": boards or [{"name": "src", "block": "test_system:source_board"},
                               {"name": "dut", "block": "test_system:load_board"}],
           "link": links, "run": run or {"stop": 1e-9}}
    return System(tmp_path / "quirket.toml", cfg)


def test_direct_link_joins_nets_and_prefixes_names(tmp_path):
    s = make(tmp_path, [{"from": "src.P", "to": "dut.P"}])
    c = s.build()
    assert set(c.blocks) == {"src/V", "src/RS", "dut/RL"}
    assert c.blocks["dut/RL"]._nets["a"] == "src/OUT"  # the 'from' side names the joined net
    assert c.blocks["src/V"]._nets["n"] == "GND"  # ground stays shared
    _, r = s.run()
    assert r.v("src/OUT").y[-1] == pytest.approx(0.5, rel=1e-9)
    h = c.hierarchy
    assert list(h["boards"]) == ["src", "dut"]
    assert h["links"][0]["pins"] == {"1": "1", "2": "2"}
    assert h["boards"]["dut"]["ports"]["P"]["1"] == "src/OUT"


def test_pin_map_and_unmatched_pins(tmp_path):
    s = make(tmp_path, [{"from": "src.P", "to": "dut.P", "pins": {"1": "1"}}])
    c = s.build()
    rec = c.hierarchy["links"][0]
    assert rec["unmatched"] == {"from": ["2"], "to": ["2"]}


def test_link_errors_name_what_is_wrong(tmp_path):
    with pytest.raises(ValueError, match="no port 'Q'"):
        make(tmp_path, [{"from": "src.Q", "to": "dut.P"}]).build()
    with pytest.raises(ValueError, match="no board 'x'"):
        make(tmp_path, [{"from": "x.P", "to": "dut.P"}]).build()
    with pytest.raises(ValueError, match="unknown pins"):
        make(tmp_path, [{"from": "src.P", "to": "dut.P", "pins": {"1": "9"}}]).build()


def two_wire(c, volts=1.0):
    c.add(VSource("V", p="SRC", n="GND", dc=volts))
    c.add(Resistor("RS", "SRC", "A", 120.0))
    c.add(Resistor("RB", "B", "GND", 0.001))
    return {"P": {"1": "A", "2": "B"}}


def term(c):
    c.add(Resistor("RT", "A", "B", 120.0))
    return {"P": {"1": "A", "2": "B"}}


def test_via_cable_puts_a_line_between_the_boards(tmp_path):
    s = make(tmp_path, [{"from": "src.P", "to": "dut.P",
                         "via": {"block": "TwistedPair", "pairs": [["1", "2"]], "length": 2.0}}],
             boards=[{"name": "src", "block": "test_system:two_wire"},
                     {"name": "dut", "block": "test_system:term"}], run={"stop": 200e-9})
    c, r = s.run()
    assert c.hierarchy["links"][0]["blocks"] == ["link1/W1"]
    w = c.blocks["link1/W1"]._nets
    assert (w["a1"], w["a2"]) == ("src/A", "dut/A")
    v = r.v("dut/A").y - r.v("dut/B").y
    assert v[-1] == pytest.approx(0.5, rel=1e-3)  # matched line: half the source at the far end


def test_touchstone_board_and_project_load(tmp_path):
    f = tmp_path / "thru.s2p"
    f.write_text("# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n2 0 0 1 0 1 0 0 0\n")
    (tmp_path / "quirket.toml").write_text(
        '[[board]]\nname = "a"\ntouchstone = "thru.s2p"\n\n'
        '[[board]]\nname = "b"\ntouchstone = "thru.s2p"\n\n'
        '[[link]]\nfrom = "a.P2"\nto = "b.P1"\n')
    from quirket import project

    s = project.load(tmp_path)
    assert isinstance(s, System)
    c = s.build()
    assert c.hierarchy["boards"]["a"]["kind"] == "touchstone"
    assert c.hierarchy["boards"]["b"]["ports"]["P1"]["1"] == "a/P2"
    sp = c.sparams(np.array([1.5e9]), ["a/P1", "b/P2"])
    assert abs(sp.s[0, 1, 0]) == pytest.approx(1.0, abs=1e-6)  # two thrus in cascade


def test_saved_run_keeps_the_hierarchy(tmp_path):
    from quirket.results import load

    s = make(tmp_path, [{"from": "src.P", "to": "dut.P"}])
    s.run(save_to=tmp_path / "r.qres")
    info = load(tmp_path / "r.qres").info
    assert info["hierarchy"]["links"][0]["from"] == "src.P"
    assert info["meta"]["system"] is True


def test_revc_system_builds_with_far_end_boards():
    from quirket import project

    s = project.load(HERE.parent / "examples" / "revc_system")
    c = s.build()
    h = c.hierarchy
    assert len(h["boards"]) == 9 and len(h["links"]) == 8
    assert h["boards"]["shield"]["kind"] == "project"
    assert {"J1", "J8"} <= set(h["boards"]["shield"]["ports"])
    assert "shield/MEGA" in c.blocks and "far3/U2" in c.blocks
    assert not any(n.startswith("shield/F") for n in c.blocks)  # far-end fixtures left out
    assert c.blocks["link1/W1"]._nets["a2"] == "far1/RA"
    assert s.stop == pytest.approx(s.boards["shield"]["stop"])


def test_project_blocks_table_maps_a_flagged_part(tmp_path):
    """[blocks] gives a part with no library model a block from a file under the project."""
    from quirket.io.kicad import Component, Netlist
    from quirket.project import Project

    (tmp_path / "blocks").mkdir()
    (tmp_path / "blocks" / "mypart.py").write_text(
        "from quirket.core.block import Analog, Block, Param\n\n"
        "class MyPart(Block):\n"
        "    a = Analog(number='1')\n    b = Analog(number='2')\n"
        "    r = Param(1e3, 'ohm', 'test')\n\n"
        "    def build(self, b):\n        b.resistor(self.a, self.b, self.r)\n")
    pr = Project(tmp_path / "quirket.toml", {"board": {}, "blocks": {"X1": {"block": "blocks/mypart.py:MyPart",
                                                                           "params": {"r": 2e3}}}})
    nl = Netlist("t", {"X1": Component("X1", "weird", pins={"1": "/A", "2": "GND"})}, {})
    pr.read_netlist = lambda: nl
    c = pr.build()
    assert type(c.blocks["X1"]).__name__ == "MyPart"
    assert c.blocks["X1"]._params["r"] == 2e3 and c.blocks["X1"]._nets == {"a": "A", "b": "GND"}
    assert [r.rule for r in pr.rows] == ["project block"]


def test_nodes_a_block_names_follow_the_links_joins():
    """A block under a board prefix that names its own nodes (board copper) gets the prefix,
    and then the name a link gave the joined net, so copper on a linked port net stays joined
    to the other board."""
    from quirket.core.block import Block
    from quirket.core.circuit import Circuit

    class Copper(Block):  # no pins: builds on node names, as board copper does
        def build(self, b):
            b.resistor("N@J1.1", "N", 1.0)
            b.resistor("N", "GND", 1.0)

    c = Circuit("sys")
    blk = c.add(Copper("a/trace:N"))
    blk._node_prefix = "a/"
    joined = {"a/N@J1.1": "b/M@J2.1"}
    c.node_alias = lambda n: joined.get(n, n)
    c._elements, c._watches = [], []
    blk.build(__import__("quirket.core.circuit", fromlist=["Builder"]).Builder(c, blk))
    nodes = sorted({x for el in c._elements for x in el.nodes})
    assert nodes == ["GND", "a/N", "b/M@J2.1"]
