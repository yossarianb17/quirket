"""Board RF lines (``[rf] board_lines``) in a system of linked boards, and the nets they reach.

Reference for the linked chain: the cascade of the solved line of each routed piece and the
attenuator's own S-parameters, |dS21| <= 1e-9. The BER test on the same path: its gain is that
S21 (1e-6 dB) and a flat 6 dB pad and short lines leave Eb/N0 at the ideal (0.01 dB).
"""

import numpy as np
import pytest

from quirket.io.kicad_pcb import read_pcb
from quirket.layout.graph import build_graph
from quirket.layout.stackup import Stackup
from quirket.rf import Network
from quirket.rf.board import line_for

# 0.36 mm microstrip on 0.2 mm FR4 over a ground pour: J1 -> 19.5 mm -> U1 (an attenuator) ->
# 19.5 mm -> J2. A DC-block capacitor C1 sits in series on RF_OUT when ``cap`` is set.
PCB = """(kicad_pcb (version 20240108) (generator pcbnew)
  (setup (stackup (layer "F.Cu" (type "copper") (thickness 0.035))
      (layer "dielectric 1" (type "core") (thickness 0.2) (epsilon_r 4.3) (loss_tangent 0.02))
      (layer "B.Cu" (type "copper") (thickness 0.035))))
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
  (net 0 "") (net 1 "/RF_IN") (net 2 "/RF_OUT") (net 3 "GND") (net 4 "/OUT")
  (footprint "Connector:SMA" (layer "F.Cu") (at 5 10) (property "Reference" "J1")
    (property "Value" "SMA")
    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu") (net 1 "/RF_IN")))
  (footprint "RF:ATT" (layer "F.Cu") (at 25 10) (property "Reference" "U1")
    (property "Value" "ATT")
    (pad "1" smd rect (at -0.5 0) (size 0.36 0.36) (layers "F.Cu") (net 1 "/RF_IN"))
    (pad "2" smd rect (at 0.5 0) (size 0.36 0.36) (layers "F.Cu") (net 2 "/RF_OUT")))
  (footprint "Connector:SMA" (layer "F.Cu") (at 45 10) (property "Reference" "J2")
    (property "Value" "SMA")
    (pad "1" smd rect (at 0 0) (size 0.36 0.36) (layers "F.Cu") (net {jnet} "{jname}")))
  {cap}
  (segment (start 5 10) (end 24.5 10) (width 0.36) (layer "F.Cu") (net 1))
  (segment (start 25.5 10) (end {seg_end} 10) (width 0.36) (layer "F.Cu") (net 2))
  (zone (net 3) (net_name "GND") (layer "B.Cu")
    (filled_polygon (layer "B.Cu") (pts (xy 0 0) (xy 50 0) (xy 50 20) (xy 0 20))))
)
"""
CAP = """(footprint "C:0402" (layer "F.Cu") (at 45.5 10) (property "Reference" "C1")
    (property "Value" "100n")
    (pad "1" smd rect (at -0.5 0) (size 0.36 0.36) (layers "F.Cu") (net 2 "/RF_OUT"))
    (pad "2" smd rect (at 0.5 0) (size 0.36 0.36) (layers "F.Cu") (net 4 "/OUT")))"""
ATT = 10 ** (-6 / 20)


def board(d, cap=False):
    d.mkdir()
    fill = ({"jnet": 4, "jname": "/OUT", "cap": CAP.replace("45.5", "40"), "seg_end": 39.5}
            if cap else {"jnet": 2, "jname": "/RF_OUT", "cap": "", "seg_end": 45})
    (d / "board.kicad_pcb").write_text(PCB.format(**fill))
    f = np.linspace(0.1, 10, 100)
    (d / "att.s2p").write_text("# GHz S RI R 50\n" + "".join(
        f"{x:.6f} 0 0 {ATT} 0 {ATT} 0 0 0\n" for x in f))
    (d / "quirket.toml").write_text("""
[board]
pcb = "board.kicad_pcb"
netlist_from_pcb = true
[blocks]
U1 = {{ touchstone = "att.s2p" }}
[layout]
nets = ["RF_IN", "RF_OUT"]
[rf]
board_lines = true
""")
    return d


@pytest.fixture
def system(tmp_path):
    board(tmp_path / "att")
    (tmp_path / "quirket.toml").write_text(
        '[system]\nname = "chain"\n\n[[board]]\nname = "a"\nproject = "att"\n\n'
        '[[board]]\nname = "b"\nproject = "att"\n\n[[link]]\nfrom = "a.J2"\nto = "b.J1"\n')
    return tmp_path


def test_linked_boards_with_board_lines_sparams_and_ber(system):
    from quirket.app.runs import run_ber, run_sparams
    from quirket.rf import touchstone
    from quirket.system import load as load_system

    c = load_system(system / "quirket.toml").build()
    c._elaborate()
    lines = [e for e in c._elements if type(e).__name__ == "ACLine"]
    assert len(lines) == 4
    for e in lines:  # each line on its own board's nodes, joined at the link
        board_ = e.block.split("/")[0]
        assert all(n in ("GND", "0") or "/" in n for n in e.nodes), e.nodes
        assert e.block.startswith(board_ + "/rftrace:")

    out = system / "o"
    out.mkdir()
    run_sparams(system / "quirket.toml", out, {"ports": "a/RF_IN,b/RF_OUT", "f_start": "1e9",
                                               "f_stop": "9e9", "points": "9"})
    got = touchstone.read(out / "sparams.s2p")
    f = np.asarray(got.f)
    pcb = read_pcb(system / "att" / "board.kicad_pcb")
    ln = line_for(pcb, Stackup.from_pcb(pcb), build_graph(pcb, "/RF_IN").segments[0])
    piece = ln.network(f, 19.5e-3)
    att = Network(f, np.array([[[0, ATT], [ATT, 0]]] * len(f), complex), 50.0)
    ref = piece.cascade(att).cascade(piece).cascade(piece).cascade(att).cascade(piece)
    assert np.max(np.abs(got.s[:, 1, 0] - ref.s[:, 1, 0])) < 1e-9

    r = run_ber(system / "quirket.toml", out, {"ports": "a/RF_IN,b/RF_OUT",
                                               "band": "2e9 2.2e9", "rates": "5e6"})["summary"]
    row = next(x for x in r["rows"] if x["position"] == "centre")
    s21 = Network(np.array([row["fc"]]), np.array([[[0, ATT], [ATT, 0]]]), 50.0)
    one = ln.network(s21.f, 19.5e-3)
    g = one.cascade(s21).cascade(one).cascade(one).cascade(s21).cascade(one).s[0, 1, 0]
    assert row["gain_db"] == pytest.approx(20 * np.log10(abs(g)), abs=1e-6)
    assert abs(row["ebn0_db"] - r["ideal_ebn0_db"]) < 0.01


def test_a_net_joined_to_rf_through_a_dc_block_becomes_a_line(tmp_path):
    """RF_OUT carries the attenuator's RF pin and a series capacitor: the envelope carries it
    (R, L and C pass the RF domain on), so it becomes lines too, as RF_IN does."""
    from quirket.project import load

    p = load(board(tmp_path / "capb", cap=True))
    c = p.build()
    assert {"rftrace:RF_IN", "rftrace:RF_OUT"} <= set(c.blocks)
    assert "trace:RF_OUT" not in c.blocks


def test_rf_reach_stops_at_a_digital_or_active_pin():
    from types import SimpleNamespace as NS

    from quirket.blocks.passive import Capacitor
    from quirket.core.block import RF, Block, Digital
    from quirket.core.circuit import Circuit
    from quirket.rf.board import rf_reach

    class RFPart(Block):
        def pins(self):
            return {"p": RF()}

    class Logic(Block):
        def pins(self):
            return {"a": Digital()}

    c = Circuit("t")
    c.add(RFPart("U1", p="A"))
    c.add(Capacitor("C1", a="A", b="B", c=1e-9))
    c.add(Capacitor("C2", a="B", b="D", c=1e-9))
    c.add(Logic("U2", a="D"))
    rep = NS(models={q: NS(net=q, pin_nodes={}) for q in ("A", "B", "D")})
    assert rf_reach(c, rep) == {"A": True, "B": True, "D": False}


def test_line_values_are_memoised_per_frequency():
    from quirket.rf.board import SolvedLine

    sl = SolvedLine(50.0, 3.2, "microstrip", 0.36e-3, 0.2e-3, 4.3, 35e-6, 0.02)
    zc, g = sl.at(2e9)
    f = np.array([2e9])
    assert zc == sl.zc(f)[0] and g == sl.gamma(f)[0]
    assert sl.at(2e9) is sl.at(2e9)
