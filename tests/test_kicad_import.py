"""M3: KiCad project import (default mapping rules, PCB reader, schematic/board cross-check)."""

import dataclasses
import math
from pathlib import Path

import pytest

from quirket.boards.rs422_revc import DEFAULT_NETLIST, revc_rules
from quirket.io.kicad import Component, build_circuit, find_kicad_cli, read_netlist, read_project
from quirket.io.kicad_pcb import crosscheck, read_pcb, to_board
from quirket.library import default_rules

MINI = Path(__file__).parent / "fixtures" / "kicad_mini"


def _rows(nl, **kw):
    _, rows = build_circuit(nl, default_rules(**kw))
    return {r.ref: r for r in rows}


def test_default_rules_map_the_fixture():
    rows = _rows(read_netlist(MINI / "mini.net"))
    assert rows["R1"].rule == "passive" and rows["R1"].blocks == ["R1"]
    assert rows["C1"].blocks == ["C1"]  # '4,7uF 10V' reads as 4.7 uF
    assert rows["U1"].rule == "part library" and rows["U1"].blocks == ["U1.1"]
    assert rows["J1"].rule == "connector" and rows["J1"].flag
    assert rows["Q1"].rule == "no model" and "2N3904" in rows["Q1"].flag


def test_quirket_field_params_and_overrides():
    nl = read_netlist(MINI / "mini.net")
    c, _ = build_circuit(nl, default_rules())
    assert math.isclose(c.blocks["U1.1"].t_pd, 20e-9)
    c, _ = build_circuit(nl, default_rules(params={"U1": {"t_pd": 30e-9}}))
    assert math.isclose(c.blocks["U1.1"].t_pd, 30e-9)


def test_quirket_field_skip_and_unknown():
    rules = default_rules()

    def first(comp):
        return next(r for r in rules if r.match(comp))

    skip = Component("U9", "LM358", fields={"Quirket": "skip: op-amp not on the signal path"})
    assert first(skip).make(skip, {}) == "op-amp not on the signal path"
    bad = Component("U9", "LM358", fields={"Quirket": "nosuchpart"})
    assert "not in the part library" in first(bad).make(bad, {})


def test_upper_case_suffixes_and_parts_not_fitted():
    from quirket.io.kicad import parse_value

    assert parse_value("150P") == pytest.approx(150e-12)
    assert parse_value("4N7") == pytest.approx(4.7e-9)
    assert parse_value("10U") == pytest.approx(10e-6)
    assert parse_value("1M") == 1e6  # M stays mega
    rules = default_rules()
    for comp in (Component("R1817", "DNI"), Component("C5", "100n DNP"),
                 Component("R3", "10k", fields={"DNP": "1"})):
        rule = next(r for r in rules if r.match(comp))
        assert rule.name == "not fitted" and "not fitted" in rule.make(comp, {})
    fitted = Component("C6", "10NF")
    assert next(r for r in rules if r.match(fitted)).name == "passive"


def test_kicad_sim_fields():
    rules = default_rules()
    cases = [
        (Component("V1", "5", fields={"Sim.Device": "V", "Sim.Params": "dc=5"}), "VSource"),
        (Component("C3", "22uF 10V", fields={"Sim.Device": "SPICE",
                                             "Sim.Params": 'type="C" model="100n" lib=""'}),
         "Capacitor"),
        (Component("V2", "x", fields={"Sim.Device": "V", "Sim.Type": "SIN"}), None),
    ]
    for comp, cls in cases:
        rule = next(r for r in rules if r.match(comp))
        out = rule.make(comp, {"1": "A", "2": "GND"})
        if cls is None:
            assert isinstance(out, str) and "SIN" in out
        else:
            assert type(out[0]).__name__ == cls


def test_default_rules_match_revc_rules():
    """The generic rules map the rev C netlist exactly as the hand-written rev C rules did."""
    nl = read_netlist(DEFAULT_NETLIST)
    _, a = build_circuit(nl, revc_rules())
    _, b = build_circuit(nl, default_rules())
    assert [(r.ref, r.blocks, bool(r.flag)) for r in a] == [(r.ref, r.blocks, bool(r.flag))
                                                          for r in b]


def test_pcb_reader_fixture():
    pcb = read_pcb(MINI / "mini.kicad_pcb")
    assert pcb.copper == ["F.Cu", "B.Cu"]
    assert pcb.stackup[1]["epsilon_r"] == 4.5
    r1, r2 = pcb.footprints["R1"], pcb.footprints["R2"]  # fp_text and KiCad 8 property refs
    p = {q.number: q for q in r1.pads}
    assert (p["2"].x, p["2"].y, p["2"].net) == (10.8, 20.0, "/SIG")
    q = {q.number: q for q in r2.pads}
    # footprint at 90 deg: local (5, 0) -> board (20, 15); drill offset (0, 0.4) in the pad's
    # 90 deg frame moves the copper to (20.4, 15)
    assert math.isclose(q["2"].x, 20.0, abs_tol=1e-12) and math.isclose(q["2"].y, 15.0)
    assert math.isclose(q["2"].cx, 20.4) and math.isclose(q["2"].cy, 15.0, abs_tol=1e-12)
    items = pcb.net_items("/SIG")
    assert len(items["pads"]) == 2 and len(items["tracks"]) == 2
    assert math.isclose(pcb.routed_length("/SIG"), 4.2 + math.pi * 2.5)  # line + half circle
    gnd = pcb.net_items("GND")
    assert len(gnd["vias"]) == 1 and len(gnd["zones"]) == 1
    assert len(pcb.outline) == 4


def test_to_board_rotation():
    x, y = to_board(0, 0, 90, 1, 0)
    assert math.isclose(x, 0, abs_tol=1e-12) and math.isclose(y, -1)


def test_crosscheck_fixture_and_broken_copy():
    nl = read_netlist(MINI / "mini.net")
    pcb = read_pcb(MINI / "mini.kicad_pcb")
    cc = crosscheck(nl, pcb)
    assert cc.missing_on_board == ["C1", "J1", "Q1", "U1"]
    assert not cc.pin_mismatch and not cc.extra_on_board
    # rename the SIG net on R2's pad only: a broken board
    r2 = pcb.footprints["R2"]
    r2.pads[0] = dataclasses.replace(r2.pads[0], net="/SIG_RENAMED")
    cc = crosscheck(nl, pcb)
    assert ("R2", "1", "/SIG", "/SIG_RENAMED") in cc.pin_mismatch
    assert not cc.clean and "SIG_RENAMED" in cc.report()


def test_crosscheck_detects_short():
    nl = read_netlist(MINI / "mini.net")
    pcb = read_pcb(MINI / "mini.kicad_pcb")
    r1 = pcb.footprints["R1"]
    r1.pads[0] = dataclasses.replace(r1.pads[0], net="/SIG")  # +5V pad on SIG
    cc = crosscheck(nl, pcb)
    assert cc.pin_mismatch and not cc.clean


@pytest.mark.skipif(find_kicad_cli() is None, reason="kicad-cli not installed")
def test_read_project_via_kicad_cli(tmp_path):
    demo = Path("/usr/share/kicad/demos/simulation/rectifier/rectifier.kicad_pro")
    if not demo.exists():
        pytest.skip("KiCad demo projects not installed")
    nl = read_project(demo)
    rows = _rows(nl)
    assert rows["R1"].blocks == ["R1"] and rows["D1"].flag  # 1N4148 needs a model


def test_project_toml_reproduces_m2_board(tmp_path):
    """quirket.toml for rev C builds the same circuit as the M2 Python board."""
    import numpy as np

    from quirket.boards.rs422_revc import make_board
    from quirket.project import load
    from quirket.results import load as load_result

    pr = load(Path(__file__).parents[1] / "boards" / "rs422_uart_revC" / "reconstructed.quirket.toml")
    pr.config["stimulus"]["U1"]["bytes"] = 1
    circuit, r = pr.run(save_to=tmp_path / "revc.qres")
    board, _, _ = make_board(n_bytes=1)
    r2 = board.run(r.stop, record="all")
    assert np.array_equal(r.v("TX1_A").y, r2.v("TX1_A").y)
    assert all(bytes(r.block(f"F{ch}RX").received) == circuit.data[ch] for ch in range(1, 9))
    saved = load_result(tmp_path / "revc.qres")
    assert np.array_equal(saved.v("RX5_A").y, r.v("RX5_A").y)
    assert saved.d("F1_RXD").events == r.d("F1_RXD").events
    assert saved.blocks["U2.1"]["Y"] == "TX1_A"


def test_cli_import_and_check(capsys):
    from quirket.cli import main

    assert main(["import", str(MINI / "mini.net")]) == 0
    assert "6 parts" in capsys.readouterr().out
    assert main(["check", str(MINI / "mini.net"), "--pcb", str(MINI / "mini.kicad_pcb")]) == 1
    assert "on schematic, not on board" in capsys.readouterr().out


REVC = Path(__file__).parents[1] / "boards" / "rs422_uart_revC"


def test_real_revc_imports_and_matches_its_layout():
    from quirket.project import load

    pr = load(REVC)
    circuit = pr.build()
    assert not [r.ref for r in pr.rows if not r.blocks and not r.flag]
    assert {r.ref for r in pr.rows if not r.blocks} == {"A1"} | {f"J{i}" for i in range(1, 9)}
    # 10 k TXD pull-ups R1-R8 and the DE pull-up R9
    assert sorted(pr.pulls, key=lambda r: int(r[1:])) == [f"R{i}" for i in range(1, 10)]
    # enables strapped to a rail: driver G# (U1, U2) and receiver G / G# are not modelled yet
    assert sorted(pr.ties) == sorted(f"U{u}.{c}.G_N" for u in (1, 2) for c in range(1, 5))
    assert circuit.blocks["U1.1"]._nets["G"] == "DE"
    assert "MEGA" in circuit.blocks and "D1" in circuit.blocks
    pcb = read_pcb(pr.file("pcb"))
    assert crosscheck(pr.netlist, pcb).clean
    assert pcb.copper == ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    # the design's own length-matching report: RX1 P is 0.43 mm longer than N
    assert math.isclose(pcb.routed_length("/RX1_P") - pcb.routed_length("/RX1_N"), 0.43,
                        abs_tol=1e-3)


def test_viewer_html_export_holds_the_run(tmp_path):
    """The self-contained viewer page carries the stored samples exactly."""
    import base64
    import gzip
    import json
    import re

    import numpy as np

    from quirket.io.kicad_pcb import read_pcb
    from quirket.project import load as load_project
    from quirket.results import load as load_result
    from quirket.viewer import ViewerData
    from quirket.viewer.export import export_html

    q = tmp_path / "revc.qres"
    _, _res = load_project(Path(__file__).parent.parent / "boards" / "rs422_uart_revC").run(
        save_to=q)
    saved = load_result(q)
    data = ViewerData(saved, read_pcb(saved.meta["pcb"]), title="rev C")
    html = export_html(data, tmp_path / "v.html").read_text()
    payload = json.loads(re.search(r"window.__QUIRKET_STATIC=(.*?);</script>", html,
                                   re.DOTALL).group(1))
    unpack = lambda s: np.frombuffer(gzip.decompress(base64.b64decode(s)), "<f8")
    t, y = unpack(payload["t"]), unpack(payload["y"]).reshape(len(payload["cols"]), -1)
    assert np.array_equal(t, saved.t)
    for k, n in enumerate(payload["cols"]):
        assert np.array_equal(y[k], saved._analog[:, saved._col[n]]), n
    assert set(payload["digital"]) == set(saved.info["digital"]) - set(payload["cols"])
    assert payload["board"]["footprints"]
    assert "app.js" not in html and "style.css" not in html


def test_viewer_session_opens_projects_and_results(tmp_path):
    """The page's project field: resolve paths, refuse what it cannot run, load a result."""
    import json
    import time
    import urllib.request

    from quirket.viewer import serve
    from quirket.viewer.session import resolve

    board = Path(__file__).parent.parent / "boards" / "rs422_uart_revC"
    assert resolve(str(board)) == ("project", board / "quirket.toml")
    assert resolve(str(board / "kicad")) == ("project", board / "quirket.toml")
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "x.kicad_pro").write_text("{}")
    with pytest.raises(ValueError, match="without a quirket.toml"):
        resolve(str(bare))
    with pytest.raises(ValueError, match="does not exist"):
        resolve(str(tmp_path / "nope"))

    from quirket.project import load as load_project

    q = tmp_path / "revc.qres"
    load_project(board).run(save_to=q)
    from quirket import trust

    srv, url = serve(None, open_browser=False, block=False)
    try:
        auth = {"X-Quirket-Key": trust.key()}
        get = lambda p: json.loads(urllib.request.urlopen(urllib.request.Request(url + p, headers=auth)).read())
        assert get("api/info")["empty"]

        def post(path, header=True):
            req = urllib.request.Request(url + "api/load", data=json.dumps({"path": path}).encode(),
                                         headers={"X-Quirket": "1", **auth} if header else {})
            try:
                return json.loads(urllib.request.urlopen(req).read())
            except urllib.error.HTTPError as e:
                return {"http": e.code}

        assert post(str(q), header=False) == {"http": 404}  # other pages cannot load things
        for bad in ("..%5c..%5cpyproject.toml", "..%2f..%2fpyproject.toml", "data.py"):
            with pytest.raises(urllib.error.HTTPError):  # only the page's own three files
                urllib.request.urlopen(url + bad)
        req = urllib.request.Request(url + "api/info", headers={"Host": "evil.example", **auth})
        with pytest.raises(urllib.error.HTTPError):  # DNS rebinding: wrong Host is refused
            urllib.request.urlopen(req)
        req = urllib.request.Request(url + "api/ls", headers={"X-Quirket": "1", "Host": "evil.example", **auth})
        with pytest.raises(urllib.error.HTTPError):  # DNS rebinding: wrong Host is refused
            urllib.request.urlopen(req)
        assert "error" in post(str(tmp_path / "nope"))
        st = post(str(q))
        for _ in range(100):
            st = get("api/status")
            if st["state"] != "running":
                break
            time.sleep(0.1)
        assert st["state"] == "ready" and st["version"] == 1
        info = get("api/info")
        assert not info.get("empty") and info["has_pcb"] and info["source"] == str(q)
        assert any(n["name"] == "TX1_P" and n["vmax"] > 3 for n in info["nets"])
    finally:
        srv.shutdown()


def test_viewer_folder_browser_lists_projects(tmp_path):
    from quirket.viewer.session import list_dir

    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "quirket.toml").write_text("")
    (tmp_path / "plain").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "run.qres").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("")
    d = list_dir(str(tmp_path))
    assert {(i["name"], i["kind"]) for i in d["items"]} == {
        ("proj", "project"), ("plain", "dir"), ("run.qres", "qres")}
    assert d["parent"] == str(tmp_path.resolve().parent) and not d["is_project"]
    assert list_dir(str(tmp_path / "proj"))["is_project"]
    with pytest.raises(ValueError):
        list_dir(str(tmp_path / "missing"))


def test_netlist_from_pcb_matches_the_exported_netlist(tmp_path):
    """A board with no exported netlist can be imported from its .kicad_pcb: on rev C the PCB
    gives the same parts, values and pin-to-net map as KiCad's own netlist export (board-only
    fiducials left out)."""
    from quirket import project as qp
    from quirket.io.kicad import read_netlist
    from quirket.io.kicad_pcb import netlist_from_pcb

    revc = Path(__file__).parent.parent / "boards" / "rs422_uart_revC" / "kicad"
    ref = read_netlist(revc / "build" / "rs422_uart.net")
    got = netlist_from_pcb(revc / "rs422_uart.kicad_pcb")
    assert set(got.components) == set(ref.components)
    for r, c in ref.components.items():
        assert (got.components[r].value, got.components[r].pins) == (c.value, c.pins), r
    # a project can name the PCB alone
    (tmp_path / "quirket.toml").write_text(
        f'[board]\nname = "x"\npcb = "{(revc / "rs422_uart.kicad_pcb").as_posix()}"\n'
        "netlist_from_pcb = true\n")
    pr = qp.load(tmp_path / "quirket.toml")
    assert set(pr.read_netlist().components) == set(ref.components)


AMP_NET = """(export (version "E")
  (components
    (comp (ref "U2") (value "AMP") (footprint "x"))
    (comp (ref "L1") (value "18nH") (footprint "x"))
    (comp (ref "L2") (value "39nH") (footprint "x"))
    (comp (ref "C3") (value "100pF") (footprint "x"))
    (comp (ref "J1") (value "SMA") (footprint "x"))
    (comp (ref "J2") (value "SMA") (footprint "x")))
  (nets
    (net (code "1") (name "/IN") (node (ref "U2") (pin "1")) (node (ref "L1") (pin "1")) (node (ref "J1") (pin "1")))
    (net (code "2") (name "/AMP_OUT") (node (ref "U2") (pin "2")) (node (ref "C3") (pin "1")) (node (ref "L2") (pin "2")))
    (net (code "3") (name "/OUT") (node (ref "C3") (pin "2")) (node (ref "J2") (pin "1")))
    (net (code "4") (name "+5V") (node (ref "L2") (pin "1")))
    (net (code "5") (name "GND") (node (ref "U2") (pin "3")) (node (ref "L1") (pin "2"))
      (node (ref "J1") (pin "2")) (node (ref "J2") (pin "2")))))
"""


def test_parts_covered_by_another_parts_model(tmp_path):
    """``covered_by``: parts already inside another part's S-parameter data (an eval board's
    bias choke, match and DC block). Shunt ones (to ground or a supply) go; the series one joins
    its nets, so the board's S-parameters are exactly the file's (reference: the file itself,
    tolerance 1e-12)."""
    import numpy as np

    from quirket import project as qp
    from quirket.rf import touchstone
    from quirket.rf.analysis import sparams

    (tmp_path / "amp.net").write_text(AMP_NET)
    (tmp_path / "amp.s2p").write_text("# GHz S RI R 50\n1 0.1 0 2 0 0.01 0 0.2 0\n"
                                      "2 0.1 0.1 1.5 0.5 0.01 0 0.2 -0.1\n")
    toml = ('[board]\nname = "amp"\nnetlist = "amp.net"\n\n[[supply]]\nname = "V5"\nnet = "+5V"\n'
            'volts = 5.0\n\n[blocks]\nU2 = { touchstone = "amp.s2p", ports = { "1" = "1", "2" = "2" } }\n'
            'L1 = { covered_by = "U2" }\nL2 = { covered_by = "U2" }\nC3 = { covered_by = "U2" }\n')
    (tmp_path / "quirket.toml").write_text(toml)
    pr = qp.load(tmp_path / "quirket.toml")
    c = pr.build()
    rows = {r.ref: r for r in pr.rows}
    assert {rows[r].rule for r in ("L1", "L2", "C3")} == {"covered by another model"}
    assert rows["C3"].flag == "inside U2's model" and not rows["C3"].blocks
    assert c.blocks["U2"]._nets["port2"] == "OUT"  # the data ends at the far side of C3
    f = np.array([1e9, 2e9])
    got = sparams(c, f, ["IN", "OUT"], gmin=0.0)
    assert np.abs(got.s - touchstone.read(tmp_path / "amp.s2p").s).max() < 1e-12

    from quirket.app.model import project_model

    kinds = {p["ref"]: p["kind"] for p in project_model(tmp_path)["boards"][0]["parts"]}
    assert kinds["C3"] == kinds["L1"] == "covered" and kinds["U2"] == "project"

    # the covering part must touch exactly one of a series part's nets
    (tmp_path / "quirket.toml").write_text(toml.replace('C3 = { covered_by = "U2" }', 'C3 = { covered_by = "J1" }'))
    with pytest.raises(ValueError, match="needs exactly one of its nets"):
        qp.load(tmp_path / "quirket.toml").build()


def test_app_maps_a_part_as_covered(tmp_path):
    """The Parts panel's "Inside another part's model" writes ``covered_by`` to [blocks]."""
    from quirket.app.api import part_entry
    from quirket.app.workspace import Workspace

    assert part_entry({"kind": "covered", "by": "U2"}) == {"covered_by": "U2"}
    (tmp_path / "amp.net").write_text(AMP_NET)
    (tmp_path / "amp.s2p").write_text("# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n2 0 0 1 0 1 0 0 0\n")
    (tmp_path / "quirket.toml").write_text(
        '[board]\nname = "amp"\nnetlist = "amp.net"\n\n[blocks]\n'
        'U2 = { touchstone = "amp.s2p", ports = { "1" = "1", "2" = "2" } }\n')
    ws = Workspace(tmp_path / "quirket.toml")
    # the S-parameter panel shows the file's header and the pin-out it states
    (tmp_path / "amp2.s2p").write_text("! PORT-1= PIN 2,PORT-2= PIN 1.\n# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n")
    info = ws.touchstone_info("amp2.s2p")
    assert info["pinout"] == {"1": "2", "2": "1"} and info["ports"] == 2 and info["header"]
    with pytest.raises(ValueError, match="Touchstone"):
        ws.touchstone_info("quirket.toml")
    # without ports in [blocks], the header's pin-out places the ports
    from quirket import project as qp

    (tmp_path / "rev.toml").write_text('[board]\nname = "amp"\nnetlist = "amp.net"\n\n[blocks]\n'
                                       'U2 = { touchstone = "amp2.s2p" }\n')
    c = qp.load(tmp_path / "rev.toml").build()
    assert (c.blocks["U2"]._nets["port1"], c.blocks["U2"]._nets["port2"]) == ("AMP_OUT", "IN")
    out = ws.map_part(None, "C3", {"covered_by": "U2"})
    assert out["rule"] == "covered by another model"
    assert 'C3 = { covered_by = "U2" }' in (tmp_path / "quirket.toml").read_text()


def test_schmitt_parts_switch_at_their_datasheet_thresholds():
    """SN74LVC2G17 / SN74LVC1G14 library parts (reference: TI SCES381O and SCES218AA section
    5.5, the middle of the VT+ / VT- ranges at VCC 3 V; tolerance: the switching voltage of a
    slow ramp within 5 mV). A 1G14 fed by the 2G17's logic output becomes a logic input."""
    from quirket import Circuit
    from quirket.blocks import Resistor, VSource
    from quirket.library import LIBRARY, adapt_logic_inputs

    c = Circuit("schmitt")
    c.add(VSource("VIN", "IN", "GND", pwl=[(0, 0.0), (1e-3, 3.3), (2e-3, 0.0)]))
    c.add(Resistor("RL", "IN", "GND", 1e6))
    for b in LIBRARY["SN74LVC2G17"].make("U1", {"1": "IN", "6": "Y1", "2": "GND", "5": "V3"}):
        c.add(b)
    for b in LIBRARY["SN74LVC1G14"].make("U2", {"2": "Y1", "4": "YN", "3": "GND", "5": "V3"}):
        c.add(b)
    assert adapt_logic_inputs(c) == ["U2.A"]
    r = c.run(2e-3, max_step=2e-6)
    up, down = r.d("Y1").edges(1)[0], r.d("Y1").edges(-1)[0]
    assert abs(up / 1e-3 * 3.3 - 1.65) < 5e-3 and abs((2e-3 - down) / 1e-3 * 3.3 - 1.05) < 5e-3
    assert abs(r.d("YN").edges(-1)[0] - up - 3.05e-9) < 1e-12
    assert abs(r.d("YN").edges(1)[-1] - down - 3.05e-9) < 1e-12


def test_zero_ohm_links_join_their_nets(tmp_path):
    """A 0 ohm resistor is a link: its two nets become one node (the higher-level net name is
    kept), and its row says so; a 0 ohm part given a model in [blocks] is left alone."""
    from quirket import project as qp

    (tmp_path / "j.net").write_text("""(export (version "E")
  (components (comp (ref "R1") (value "0R")) (comp (ref "R2") (value "50")) (comp (ref "J1") (value "SMA")))
  (nets
    (net (code "1") (name "/IN") (node (ref "J1") (pin "1")) (node (ref "R1") (pin "1")))
    (net (code "2") (name "/CH/RFC") (node (ref "R1") (pin "2")) (node (ref "R2") (pin "1")))
    (net (code "3") (name "GND") (node (ref "R2") (pin "2")) (node (ref "J1") (pin "2")))))
""")
    (tmp_path / "quirket.toml").write_text('[board]\nname = "j"\nnetlist = "j.net"\n')
    pr = qp.load(tmp_path / "quirket.toml")
    c = pr.build()
    assert "R1" not in c.blocks and c.blocks["R2"]._nets["a"] == "IN"
    row = next(r for r in pr.rows if r.ref == "R1")
    assert row.rule == "0 ohm link"
    (tmp_path / "quirket.toml").write_text('[board]\nname = "j"\nnetlist = "j.net"\n\n[blocks]\n'
                                           'R1 = { skip = "kept apart" }\n')
    c = qp.load(tmp_path / "quirket.toml").build()
    assert c.blocks["R2"]._nets["a"] == "CH/RFC"


def test_a_covered_series_part_on_copper_is_a_jumper(tmp_path):
    """With either net modelled as copper, a covered series part keeps both nets and joins them
    through the jumper resistance, so each net keeps its own copper; without copper it merges
    them as before."""
    from quirket.io.kicad import read_netlist
    from quirket.library import JUMPER_R
    from quirket.project import covered_merges, project_block_rules

    (tmp_path / "amp.net").write_text(AMP_NET)
    nl = read_netlist(tmp_path / "amp.net")
    table = {"C3": {"covered_by": "U2"}}
    assert covered_merges(nl, table, {"GND", "+5V"}) == {"/AMP_OUT": "/OUT"}
    jumpers = set()
    assert covered_merges(nl, table, {"GND", "+5V"}, apart={"OUT"}, jumpers=jumpers) == {}
    assert jumpers == {"C3"}
    rule = next(r for r in project_block_rules(".", table, {}, jumpers)
                if r.name == "covered by another model")
    (blk,) = rule.make(nl.components["C3"], {"1": "AMP_OUT", "2": "OUT@C3.2"})
    assert blk._params["r"] == JUMPER_R and set(blk._nets.values()) == {"AMP_OUT", "OUT@C3.2"}
