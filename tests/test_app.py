"""The app (M7 stages B and C): workspace edits, the /api/app/* endpoints and their guards."""

from __future__ import annotations

import base64
import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from quirket import trust

ROOT = Path(__file__).resolve().parents[1]
REVC = ROOT / "boards" / "rs422_uart_revC"


@pytest.fixture
def app(tmp_path, monkeypatch):
    from quirket.app.api import AppState

    monkeypatch.setenv("QUIRKET_HOME", str(tmp_path / "home"))  # the recent-workspaces list
    from quirket.viewer import serve

    state = AppState()
    srv, url = serve(None, open_browser=False, block=False, app=state, page="lab.html")
    base = url.rsplit("/", 1)[0]

    def call(path, body=None, header=True, host=None):
        h = {"X-Quirket": "1", "X-Quirket-Key": trust.key()} if header else {}
        if host:
            h["Host"] = host
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(base + path, data=data, headers=h)
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
                return json.loads(raw) if r.headers["Content-Type"] == "application/json" else raw
        except urllib.error.HTTPError as e:
            return json.loads(e.read()) if e.code == 400 else e.code

    yield call, tmp_path, state
    srv.shutdown()


def test_page_files_are_served(app):
    call, _, _ = app
    for f in ("lab.html", "lab.js", "lab.css", "codemirror.js", "bench.js", "tests.js"):
        assert len(call("/" + f)) > 100
    assert call("/../pyproject.toml") == 404


def test_app_endpoints_need_the_page_header_and_host(app):
    call, tmp, _ = app
    assert call("/api/app/model", header=False) == 404
    assert call("/api/app/open", {"path": str(tmp)}, header=False) == 404
    assert call("/api/app/model", host="evil.example") == 404
    assert call("/api/app/model")["kind"] == "none"


def test_import_a_kicad_board_and_give_its_flagged_part_a_block(app):
    """A fresh import of rev C (no quirket.toml) flags the Mega header; a saved block maps it."""
    call, tmp, _ = app
    ws = tmp / "ws"
    assert call("/api/app/open", {"path": str(ws), "create": True})["kind"] == "empty"
    r = call("/api/app/add_board", {"source": str(REVC / "kicad" / "rs422_uart.kicad_pro")})
    assert r["name"] == "rs422_uart"
    m = call("/api/app/model")
    assert m["kind"] == "system" and len(m["boards"]) == 1
    b = m["boards"][0]
    assert b["kind"] == "kicad" and len(b["parts"]) == 53
    assert [p["ref"] for p in b["parts"] if p["kind"] == "needs"] == ["A1"]
    assert sorted(b["ports"]) == [f"J{n}" for n in range(1, 9)]
    assert b["parts"][0]["pcb"] and b["parts"][0]["sch"]  # placed as on the board and schematic
    t = call("/api/app/template?board=rs422_uart&ref=A1")
    assert t["file"] == "blocks/a1.py" and f"class {t['cls']}(Block)" in t["code"]
    r = call("/api/app/save_block", {"board": "rs422_uart", "ref": "A1", **{k: t[k] for k in ("file", "cls", "code")}})
    assert r["spec"] == f"blocks/a1.py:{t['cls']}"
    a1 = next(p for p in call("/api/app/model")["boards"][0]["parts"] if p["ref"] == "A1")
    assert a1["kind"] == "project" and a1["blocks"][0]["cls"] == t["cls"]
    cls = call("/api/app/model")["classes"][t["cls"]]
    assert cls["editable"] and cls["file"] == "blocks/a1.py"
    assert "syntax error" in call("/api/app/save_source", {"file": "blocks/a1.py", "code": "def (:"})["error"]
    assert "inside the project" in call("/api/app/save_source", {"file": "../x.py", "code": "x = 1"})["error"]


def test_link_two_boards_and_remove_it(app):
    call, tmp, _ = app
    for n in ("a", "b"):
        d = tmp / n
        d.mkdir()
        (d / "thru.s2p").write_text("# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n2 0 0 1 0 1 0 0 0\n")
    call("/api/app/open", {"path": str(tmp / "ws"), "create": True})
    call("/api/app/add_board", {"source": str(tmp / "a" / "thru.s2p"), "name": "a"})
    call("/api/app/add_board", {"source": str(tmp / "b" / "thru.s2p"), "name": "b"})
    assert "no port 'P9'" in call("/api/app/add_link", {"from": "a.P9", "to": "b.P1"})["error"]
    call("/api/app/add_link", {"from": "a.P2", "to": "b.P1"})
    m = call("/api/app/model")
    assert [(ln["from"], ln["to"]) for ln in m["links"]] == [("a.P2", "b.P1")]
    assert "still has links" in call("/api/app/remove_board", {"name": "a"})["error"]
    call("/api/app/remove_link", {"index": 0})
    call("/api/app/remove_board", {"name": "a"})
    assert [b["name"] for b in call("/api/app/model")["boards"]] == ["b"]


def test_dropped_files_are_copied_under_imports_only(app):
    call, tmp, _ = app
    call("/api/app/open", {"path": str(tmp / "ws"), "create": True})
    enc = base64.b64encode(b"x").decode()
    assert "not a file name" in call("/api/app/upload", {"folder": "x", "files": [{"path": "../../evil", "data": enc}]})["error"]
    r = call("/api/app/upload", {"folder": "../brd", "files": [{"path": "kicad/a.net", "data": enc}]})
    assert Path(r["dir"]) == (tmp / "ws" / "imports" / "brd").resolve()
    assert (tmp / "ws" / "imports" / "brd" / "kicad" / "a.net").read_bytes() == b"x"


def test_app_shows_the_same_rule_as_the_mapping_report():
    """Stage B gate: each rev C part shows the rule the importer gives it."""
    from quirket import project
    from quirket.app.model import project_model

    pr = project.load(REVC)
    pr.build()
    want = {r.ref: r.rule for r in pr.rows}
    parts = project_model(REVC)["boards"][0]["parts"]
    got = {p["ref"]: p["rule"] for p in parts if p["origin"] == "schematic"}
    assert got == want and len(got) == 53
    # the blocks the fixtures add are components of the same shape, each with a type
    assert all(p["type"] not in ("", "unknown") for p in parts if p["origin"] == "code")


def test_system_view_data_for_revc_system():
    """Stage C data: every link once, ports on both ends, far-end blocks inside their boards."""
    from quirket.app.model import project_model

    m = project_model(ROOT / "examples" / "revc_system")
    assert [b["name"] for b in m["boards"]] == ["shield"] + [f"far{n}" for n in range(1, 9)]
    assert len(m["links"]) == 8 and len({(ln["from"], ln["to"]) for ln in m["links"]}) == 8
    ports = {f"{b['name']}.{p}" for b in m["boards"] for p in b["ports"]}
    assert all(ln["from"] in ports and ln["to"] in ports for ln in m["links"])
    far = m["boards"][1]
    assert {p["ref"] for p in far["parts"]} >= {"U1", "U2", "RX", "TX"}
    assert {p["ref"]: p["type"] for p in far["parts"] if p["ref"] in ("U1", "RT")} == {"U1": "ic", "RT": "resistor"}
    assert "TwistedPair" in m["classes"] and m["classes"]["AM26C31"]["source"].startswith("class")


def test_board_project_folder_is_refused_as_a_workspace_target(tmp_path):
    from quirket.app.workspace import Workspace

    shutil.copytree(REVC, tmp_path / "revc", ignore=shutil.ignore_patterns("runs", "review", "fab_*"))
    with pytest.raises(ValueError, match="describes one board"):
        Workspace(tmp_path / "revc").add_board(tmp_path / "revc")


def _wait(call, rid):
    import time

    for _ in range(600):
        m = call("/api/app/run?id=" + rid)
        if m["status"] != "running":
            return m
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_tests_step_runs_and_lists_results(app):
    """Stage D: transient and S-parameter runs from the app, each with a manifest."""
    call, tmp, _ = app
    ws = tmp / "ws"
    ws.mkdir()
    (ws / "thru.s2p").write_text("# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n2 0 0 1 0 1 0 0 0\n")
    (ws / "quirket.toml").write_text(
        '[[board]]\nname = "far"\nblock = "quirket.boards.rs422_far:far_end"\n\n'
        '[[board]]\nname = "a"\ntouchstone = "thru.s2p"\n\n[[board]]\nname = "b"\ntouchstone = "thru.s2p"\n\n'
        '[[link]]\nfrom = "a.P2"\nto = "b.P1"\n\n[run]\nstop = 2e-6\n')
    call("/api/app/open", {"path": str(ws)})
    assert {"transient", "sparams", "verify", "verify_sparams", "ber", "compare", "layout_effect"} == set(call("/api/app/tests"))
    m = _wait(call, call("/api/app/run", {"test": "transient", "params": {"stop": "auto"}})["id"])
    assert m["status"] == "done", m.get("error")
    assert m["files"] == ["result.qres"] and (Path(m["dir"]) / "result.qres").exists()
    assert any(s["name"] == "far/V" for s in m["summary"]["sources"])
    assert m["summary"]["stop_s"] == pytest.approx(2e-6)
    s = _wait(call, call("/api/app/run", {"test": "sparams", "params": {"ports": "a/P1, b/P2"}})["id"])
    assert s["status"] == "done", s.get("error")
    assert s["summary"]["freqs"][0] == pytest.approx(1e9)  # blank sweep: the files' data range
    assert max(abs(x) for x in s["summary"]["db"]["S21"]) < 1e-6  # two thrus in cascade
    bad = _wait(call, call("/api/app/run", {"test": "sparams", "params": {"ports": "nope"}})["id"])
    assert bad["status"] == "failed" and "no net 'nope'" in bad["error"]
    assert [r["id"] for r in call("/api/app/runs")["runs"]][:3] == [bad["id"], s["id"], m["id"]]
    assert "unknown test" in call("/api/app/run", {"test": "x"})["error"]


def _ws_channel(tmp, n_bytes=1):
    ws = tmp / "ch"
    ws.mkdir()
    (ws / "quirket.toml").write_text(
        f'[[board]]\nname = "ch"\nblock = "quirket.boards.rs422:channel_board"\n'
        f'params = {{ length = 1.0, baud = 1000000, n_bytes = {n_bytes} }}\n\n[run]\nstop = 1.6e-5\n')
    return ws


def test_verify_against_a_csv_and_compare_two_runs(app):
    """Stage E: a CSV reference (here the run itself, then offset by 10 mV) and run vs run."""
    from quirket.results import load

    call, tmp, _ = app
    ws = _ws_channel(tmp)
    call("/api/app/open", {"path": str(ws)})
    a = _wait(call, call("/api/app/run", {"test": "transient"})["id"])
    r = load(Path(a["dir"]) / "result.qres")
    t, y = r.v("ch/RXA").t, r.v("ch/RXA").y
    (ws / "same.csv").write_text("t,ch/RXA\n" + "\n".join(f"{x:.17g},{v:.17g}" for x, v in zip(t, y)))
    (ws / "off.csv").write_text("t ch/RXA\n" + "\n".join(f"{x:.17g} {v + 0.01:.17g}" for x, v in zip(t, y)))
    ok = _wait(call, call("/api/app/run", {"test": "verify", "params": {"nets": "ch/RXA", "reference": "same.csv"}})["id"])
    assert ok["status"] == "done", ok.get("error")
    assert ok["summary"]["pass"] and ok["summary"]["nets"][0]["tube_err_V"] == 0.0
    off = _wait(call, call("/api/app/run", {"test": "verify", "params": {"nets": "ch/RXA", "reference": "off.csv",
                                                                         "tol_pct": "0.1"}})["id"])
    assert off["summary"]["nets"][0]["tube_err_V"] == pytest.approx(0.01, abs=1e-9)
    assert not off["summary"]["pass"]
    cmp_ = _wait(call, call("/api/app/run", {"test": "compare", "params": {
        "run_a": a["id"], "run_b": ok["id"], "nets": "ch/RXA, ch/TXA"}})["id"])
    assert cmp_["status"] == "done", cmp_.get("error")
    assert all(x["max_abs_V"] == 0.0 for x in cmp_["summary"]["nets"])  # the same project, run twice
    bad = _wait(call, call("/api/app/run", {"test": "verify", "params": {"nets": "ch/RXA", "reference": "nope.csv"}})["id"])
    assert bad["status"] == "failed"


def test_verify_sparams_of_two_linked_boards(app):
    """Two 2-ports with S21 = 0.5 (matched) in cascade against a file with S21 = 0.25."""
    call, tmp, _ = app
    ws = tmp / "rf"
    ws.mkdir()
    (ws / "half.s2p").write_text("# GHz S RI R 50\n1 0 0 0.5 0 0.5 0 0 0\n2 0 0 0.5 0 0.5 0 0 0\n")
    (ws / "quarter.s2p").write_text("# GHz S RI R 50\n1 0 0 0.25 0 0.25 0 0 0\n2 0 0 0.25 0 0.25 0 0 0\n")
    (ws / "quirket.toml").write_text(
        '[[board]]\nname = "lna"\ntouchstone = "half.s2p"\n\n[[board]]\nname = "sw"\ntouchstone = "half.s2p"\n\n'
        '[[link]]\nfrom = "lna.P2"\nto = "sw.P1"\n')
    call("/api/app/open", {"path": str(ws)})
    m = _wait(call, call("/api/app/run", {"test": "verify_sparams", "params": {
        "ports": "lna/P1, sw/P2", "reference": "quarter.s2p", "tol_db": "0.01"}})["id"])
    assert m["status"] == "done", m.get("error")
    assert m["summary"]["pass"] and m["summary"]["worst_db"] < 1e-6
    # judge only some terms, only inside some bands: a reference that is off (S11, 2 GHz) elsewhere
    (ws / "partly.s2p").write_text("# GHz S RI R 50\n1 0 0 0.25 0 0.25 0 0 0\n2 0.5 0 0.1 0 0.25 0 0 0\n")
    m = _wait(call, call("/api/app/run", {"test": "verify_sparams", "params": {
        "ports": "lna/P1, sw/P2", "reference": "partly.s2p", "tol_db": "0.01", "terms": "s12",
        "bands": "0.5e9-1.5e9"}})["id"])
    s = m["summary"]
    assert m["status"] == "done" and s["pass"] and s["points_judged"] == 1 and s["terms"] == ["S12"]
    assert [r["judged"] for r in s["rows"]] == [False, True, False, False]
    m = _wait(call, call("/api/app/run", {"test": "verify_sparams", "params": {
        "ports": "lna/P1, sw/P2", "reference": "partly.s2p", "tol_db": "0.01", "terms": "S21"}})["id"])
    assert not m["summary"]["pass"]  # S21 is 0.1 at 2 GHz


@pytest.mark.reference
def test_verify_against_ngspice(app):
    from quirket.io import ngspice

    if not ngspice.available():
        pytest.skip("ngspice not installed")
    call, tmp, _ = app
    call("/api/app/open", {"path": str(_ws_channel(tmp))})
    m = _wait(call, call("/api/app/run", {"test": "verify", "params": {"nets": "ch/TXA, ch/RXA"}})["id"])
    assert m["status"] == "done", m.get("error")
    assert m["summary"]["pass"] and "reference.cir" in m["files"]


# ---- follow-ups: settings, undo, cancel, start page -------------------------------------------
def test_set_table_keeps_comments_and_places_keys_in_the_table(tmp_path):
    import tomllib

    from quirket.app.workspace import Workspace

    f = tmp_path / "quirket.toml"
    f.write_text('[board]\nnetlist = "x.net"\n\n[run]  # how long\nstop = 2e-05\n\n[[supply]]\nname = "V5"\n'
                 'net = "+5V"\nvolts = 5.0\n')
    ws = Workspace(tmp_path)
    ws.set_table("[run]", {"reltol": 1e-4, "stop": None})
    text = f.read_text()
    assert "[run]  # how long\nreltol = 0.0001\n\n[[supply]]" in text
    ws.set_table("[params.U1]", {"baud": 9600})
    cfg = tomllib.loads(f.read_text())
    assert cfg["run"] == {"reltol": 1e-4} and cfg["params"] == {"U1": {"baud": 9600}}
    assert cfg["supply"][0]["volts"] == 5.0
    ws.set_supplies(None, [{"name": "V5", "net": "+5V", "volts": "5.1"}, {"name": "V3", "net": "+3V3", "volts": 3.3}])
    cfg = tomllib.loads(f.read_text())
    assert [s["volts"] for s in cfg["supply"]] == [5.1, 3.3] and cfg["run"] == {"reltol": 1e-4}
    with pytest.raises(ValueError, match="volts"):
        ws.set_supplies(None, [{"name": "V5", "net": "+5V", "volts": "five"}])


def test_settings_undo_and_redo(app, tmp_path):
    call, tmp, _ = app
    ws = _ws_channel(tmp)
    before = (ws / "quirket.toml").read_text()
    call("/api/app/open", {"path": str(ws)})
    assert call("/api/app/history") == {"undo": None, "redo": None}
    r = call("/api/app/set_run", {"values": {"reltol": "1e-4", "method": "gear2"}})
    assert r["history"]["undo"] == "run settings"
    assert call("/api/app/model")["run"] == {"stop": 1.6e-5, "reltol": 1e-4, "method": "gear2"}
    assert "positive number" in call("/api/app/set_run", {"values": {"reltol": "-1"}})["error"]
    assert "trap or gear2" in call("/api/app/set_run", {"values": {"method": "euler"}})["error"]
    r = call("/api/app/set_board_params", {"board": "ch", "params": {"length": "2.0", "baud": "1000000",
                                                                      "n_bytes": "1", "model": '"lossless"'}})
    assert call("/api/app/model")["boards"][0]["params"]["length"] == 2.0
    assert "would not build" in call("/api/app/set_board_params", {"board": "ch", "params": {"nope": "1"}})["error"]
    assert call("/api/app/undo", {})["label"] == "parameters of ch"
    assert call("/api/app/undo", {})["label"] == "run settings"
    assert (ws / "quirket.toml").read_text() == before
    assert "nothing to undo" in call("/api/app/undo", {})["error"]
    assert call("/api/app/redo", {})["redo"] == "parameters of ch"
    (ws / "quirket.toml").write_text((ws / "quirket.toml").read_text() + "# edited elsewhere\n")
    assert "has changed since" in call("/api/app/undo", {})["error"]  # never overwrite someone else's edit


def test_part_parameters_and_raw_toml_from_the_app(app):
    import tomllib

    call, tmp, _ = app
    ws = tmp / "revc"
    shutil.copytree(REVC, ws, ignore=shutil.ignore_patterns("runs"))
    call("/api/app/open", {"path": str(ws)})
    r = call("/api/app/set_part_params", {"ref": "U1", "values": {"t_pd": "2e-8"}})
    assert "error" not in r, r
    assert tomllib.loads((ws / "quirket.toml").read_text())["params"]["U1"] == {"t_pd": 2e-8}
    b = call("/api/app/model")["boards"][0]
    assert b["overrides"]["U1"] == {"t_pd": 2e-8}
    assert all(x["params"]["t_pd"] == 2e-8 for x in next(p for p in b["parts"] if p["ref"] == "U1")["blocks"])
    assert "not saved" in call("/api/app/set_part_params", {"ref": "U1", "values": {"nope": "1"}})["error"]
    assert tomllib.loads((ws / "quirket.toml").read_text())["params"]["U1"] == {"t_pd": 2e-8}  # put back
    files = call("/api/app/toml")["files"]
    assert [Path(f["path"]).name for f in files] == ["quirket.toml"]
    assert "TOML" in call("/api/app/save_toml", {"file": files[0]["path"], "text": "[run\n"})["error"]
    assert "not a quirket.toml" in call("/api/app/save_toml", {"file": str(tmp / "x.toml"), "text": ""})["error"]
    call("/api/app/save_toml", {"file": files[0]["path"], "text": files[0]["text"] + "\n# note\n"})
    assert call("/api/app/undo", {})["label"] == "edit quirket.toml"
    assert call("/api/app/undo", {})["label"] == "parameters of U1"
    assert (ws / "quirket.toml").read_text() == (REVC / "quirket.toml").read_text()


def test_cancel_a_run_in_progress(app):
    import time

    call, tmp, _ = app
    ws = _ws_channel(tmp, n_bytes=16)
    (ws / "quirket.toml").write_text((ws / "quirket.toml").read_text().replace("stop = 1.6e-5", "stop = 1e-3"))
    call("/api/app/open", {"path": str(ws)})
    rid = call("/api/app/run", {"test": "transient"})["id"]
    for _ in range(100):  # until the run reports how far it is
        m = call("/api/app/run?id=" + rid)
        if m.get("progress"):
            break
        time.sleep(0.1)
    assert m["status"] == "running" and 0 < m["progress"]["t"] < m["progress"]["stop"] == pytest.approx(1e-3)
    assert call("/api/app/cancel", {"id": rid})["status"] == "cancelling"
    m = _wait(call, rid)
    assert m["status"] == "cancelled" and "progress" not in m
    assert "not running" in call("/api/app/cancel", {"id": rid})["error"]
    assert call("/api/app/runs")["runs"][0]["status"] == "cancelled"


def test_a_run_touches_no_file_that_a_reader_holds_open(app):
    """Progress comes over the pipe: nothing in the run folder changes while it runs, so a reader
    holding the manifest open (which blocks replacing it on Windows) cannot fail the run."""
    import time

    call, tmp, _ = app
    ws = _ws_channel(tmp, n_bytes=16)
    (ws / "quirket.toml").write_text((ws / "quirket.toml").read_text().replace("stop = 1.6e-5", "stop = 5e-5"))
    call("/api/app/open", {"path": str(ws)})
    r = call("/api/app/run", {"test": "transient"})
    d = ws / "runs" / r["id"]
    seen, names = [], set()
    with open(d / "manifest.json") as held:
        assert json.load(held)["status"] == "running"
        for _ in range(600):
            m = call("/api/app/run?id=" + r["id"])
            if m.get("progress"):
                seen.append(m["progress"]["t"])
            if m["status"] != "running" or (d / "result.qres").exists():
                break
            names |= {f.name for f in d.iterdir()}
            time.sleep(0.05)
    m = _wait(call, r["id"])
    assert m["status"] == "done", m.get("error")
    assert seen == sorted(seen) and names <= {"manifest.json", "run.log", "result.qres"}
    assert json.loads((d / "manifest.json").read_text())["status"] == "done"


def test_a_manifest_that_cannot_be_saved_does_not_hang_the_run(app, monkeypatch):
    from quirket.app import runs

    call, tmp, _ = app
    ws = _ws_channel(tmp)
    call("/api/app/open", {"path": str(ws)})
    real = runs.write_json

    def deny(path, data):
        if data["status"] != "running":
            raise PermissionError("held")
        real(path, data)

    monkeypatch.setattr(runs, "write_json", deny)
    m = _wait(call, call("/api/app/run", {"test": "transient"})["id"])
    assert m["status"] == "done" and "held" in m["save_error"] and "result.qres" in m["files"]


def test_a_path_on_another_drive_is_written_in_full(tmp_path, monkeypatch):
    from quirket import paths

    assert paths.relative(tmp_path / "a" / "x.net", tmp_path / "b") == "../a/x.net"

    def other_drive(p, base):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(paths.os.path, "relpath", other_drive)
    assert paths.relative(tmp_path / "x.net", tmp_path) == (tmp_path / "x.net").resolve().as_posix()


def test_json_files_are_replaced_whole_and_retried(tmp_path, monkeypatch):
    from quirket.app import store

    f = tmp_path / "a.json"
    store.write_json(f, {"n": 1})
    real, calls = store.os.replace, []

    def flaky(a, b):
        calls.append(a)
        if len(calls) < 3:
            raise PermissionError("in use")
        real(a, b)

    monkeypatch.setattr(store.os, "replace", flaky)
    store.write_json(f, {"n": 2})
    assert store.read_json(f) == {"n": 2} and len(calls) == 3


def test_what_a_run_prints_does_not_mix_with_its_messages(tmp_path):
    """Print and raw writes to standard output land in standard error; the pipe stays JSON."""
    import subprocess
    import sys

    code = """
import os, sys
import quirket.app.runs as r
def noisy(*a):
    print('hello')
    os.write(1, b'raw ')
    return {'files': [], 'summary': {}}
r.RUNNERS['noisy'] = noisy
sys.exit(r.worker(['p', '.', 'noisy', '{}']))
"""
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path,
                       check=False)
    assert p.returncode == 0, p.stderr
    assert [json.loads(x) for x in p.stdout.splitlines()] == [{"result": {"files": [], "summary": {}}}]
    assert "hello" in p.stderr and "raw" in p.stderr


def test_start_page_lists_recent_workspaces_and_examples(app):
    call, tmp, _ = app
    ws = _ws_channel(tmp)
    call("/api/app/open", {"path": str(ws)})
    st = call("/api/app/start")
    assert st["recent"][0]["path"] == str(ws.resolve())
    assert {"revc_system", "rs422_uart_revC", "m1_channel"} <= {e["name"] for e in st["examples"]}


def test_touchstone_board_summary_for_the_system_view(tmp_path):
    from quirket.app.workspace import Workspace

    (tmp_path / "half.s2p").write_text("# GHz S RI R 50\n1 0 0 0.5 0 0.5 0 0 0\n3 0 0 0.5 0 0.5 0 0 0\n")
    (tmp_path / "quirket.toml").write_text('[[board]]\nname = "a"\ntouchstone = "half.s2p"\n')
    t = Workspace(tmp_path).model()["boards"][0]["touchstone"]
    assert (t["fmin"], t["fmax"], t["ports"], t["trace"]) == (1e9, 3e9, 2, "S21")
    assert t["db"] == [pytest.approx(-6.0206, abs=1e-3)] * 2


# ---- stage F: the rest of Parts and Results ------------------------------------------------------
def test_give_parts_a_library_part_an_sparameter_file_or_leave_them_out(app):
    call, tmp, _ = app
    ws = tmp / "ws"
    call("/api/app/open", {"path": str(ws), "create": True})
    call("/api/app/add_board", {"source": str(REVC / "kicad" / "rs422_uart.kicad_pro")})
    (ws / "thru.s2p").write_text("# GHz S RI R 50\n1 0 0 1 0 1 0 0 0\n2 0 0 1 0 1 0 0 0\n")
    names = [p["name"] for p in call("/api/app/parts")["parts"]]
    assert "AM26C31" in names and len(names) == len(set(names))
    b = "rs422_uart"
    r = call("/api/app/map_part", {"board": b, "ref": "A1", "kind": "skip", "reason": "the Mega is its own board"})
    assert r["rule"] == "skipped in the project" and r["history"]["undo"] == "model of A1"
    r = call("/api/app/map_part", {"board": b, "ref": "R1", "kind": "touchstone", "file": "thru.s2p",
                                   "ports": {"1": "1", "2": "2"}})
    assert r["rule"] == "S-parameters" and r["blocks"] == ["R1"]
    r = call("/api/app/map_part", {"board": b, "ref": "U1", "kind": "part", "part": "AM26C31"})
    assert r["rule"] == "part library" and len(r["blocks"]) == 4
    assert "no part 'NOPE'" in call("/api/app/map_part", {"board": b, "ref": "U2", "kind": "part", "part": "NOPE"})["error"]
    assert "give a pin for each" in call("/api/app/map_part", {"board": b, "ref": "R2", "kind": "touchstone",
                                                               "file": "thru.s2p", "ports": {"1": "1"}})["error"]
    parts = {p["ref"]: p for p in call("/api/app/model")["boards"][0]["parts"]}
    assert parts["A1"]["kind"] == "skipped" and parts["A1"]["flag"] == "the Mega is its own board"
    assert parts["R1"]["kind"] == "project" and parts["R1"]["blocks"][0]["cls"].startswith("SParams")
    models = call("/api/app/model")["boards"][0]["models"]
    assert models["U1"] == {"part": "AM26C31"} and models["A1"] == {"skip": "the Mega is its own board"}
    call("/api/app/map_part", {"board": b, "ref": "A1", "kind": "none"})
    assert next(p for p in call("/api/app/model")["boards"][0]["parts"] if p["ref"] == "A1")["kind"] == "needs"
    for _ in range(4):
        call("/api/app/undo", {})
    assert call("/api/app/model")["boards"][0]["models"] == {}


def test_single_board_project_part_models(tmp_path):
    import tomllib

    from quirket.app.workspace import Workspace

    ws = tmp_path / "revc"
    shutil.copytree(REVC, ws, ignore=shutil.ignore_patterns("runs"))
    w = Workspace(ws)
    w.map_part(None, "R9", "skip")
    assert tomllib.loads((ws / "quirket.toml").read_text())["blocks"] == {"R9": "skip"}
    row = next(p for p in w.model()["boards"][0]["parts"] if p["ref"] == "R9")
    assert row["kind"] == "skipped" and row["rule"] == "skipped in the project"


def _rf_ws(tmp, s21=1.0):
    ws = tmp / "rf"
    ws.mkdir()
    (ws / "a.s2p").write_text(f"# GHz S RI R 50\n1 0 0 {s21} 0 {s21} 0 0 0\n3 0 0 {s21} 0 {s21} 0 0 0\n")
    (ws / "quirket.toml").write_text('[[board]]\nname = "a"\ntouchstone = "a.s2p"\n\n[[board]]\nname = "b"\n'
                                     'touchstone = "a.s2p"\n\n[[link]]\nfrom = "a.P2"\nto = "b.P1"\n')
    return ws


def test_ber_through_two_thrus_is_the_ideal_curve_and_its_report(app):
    from quirket.comms import ideal_ebn0

    call, tmp, _ = app
    call("/api/app/open", {"path": str(_rf_ws(tmp))})
    m = _wait(call, call("/api/app/run", {"test": "ber", "params": {
        "ports": "a/P1, b/P2", "rates": "10e6", "nf_db": "3"}})["id"])
    assert m["status"] == "done", m.get("error")
    s = m["summary"]
    assert s["band"] == [1e9, 3e9] and [r["position"] for r in s["rows"]] == ["low edge", "centre", "high edge"]
    centre = s["rows"][1]
    assert not centre["unknown_data"] and s["rows"][0]["unknown_data"]  # the edge rows reach past the data
    assert abs(centre["isi_loss_db"]) < 0.01 and abs(centre["gain_db"]) < 1e-6
    assert centre["ebn0_db"] - ideal_ebn0(1e-6) == pytest.approx(centre["total_loss_db"])
    assert centre["nf_loss_db"] == pytest.approx(10 * __import__("math").log10(1 + 10 ** 0.3 - 1), abs=0.01)
    assert (Path(m["dir"]) / "ber.json").exists()
    r = call("/api/app/report", {"id": m["id"]})
    assert Path(r["file"]).name == "report.html" and Path(r["file"]).exists()
    assert f"{centre['ebn0_db']:.2f} dB" in r["html"] and "<svg" in r["html"] and m["id"] in r["html"]
    bad = _wait(call, call("/api/app/run", {"test": "ber", "params": {"ports": "a/P1", "rates": "1e6"}})["id"])
    assert "input net and the output net" in bad["error"]
    assert "Status failed" in call("/api/app/report", {"id": bad["id"]})["html"]


MINI = ROOT / "tests" / "fixtures" / "kicad_mini"


def _mini_ws(tmp):
    ws = tmp / "mini"
    (ws / "kicad").mkdir(parents=True)
    for f in ("mini.kicad_pcb", "mini.net"):
        shutil.copy(MINI / f, ws / "kicad" / f)
    (ws / "quirket.toml").write_text('[board]\nnetlist = "kicad/mini.net"\npcb = "kicad/mini.kicad_pcb"\n\n'
                                     '[[supply]]\nname = "V5"\nnet = "+5V"\nvolts = 5.0\n\n[run]\nstop = 20e-9\n')
    return ws


def test_board_copper_in_a_run_and_its_effect(app):
    """Stage H: the transient's Board copper option, and the on/off comparison test."""
    call, tmp, _ = app
    ws = _mini_ws(tmp)
    call("/api/app/open", {"path": str(ws)})
    t = call("/api/app/tests")
    assert set(t["transient"]["params"]["layout"]["choices"]) == {"project", "off", "traces", "traces+power"}
    m = _wait(call, call("/api/app/run", {"test": "transient", "params": {"layout": "traces"}})["id"])
    assert m["status"] == "done", m.get("error")
    assert m["summary"]["layout"]["nets"] >= 1 and "layout.json" in m["files"]
    lay = json.loads((Path(m["dir"]) / "layout.json").read_text())
    sec = lay["nets"]["SIG"]["sections"]
    assert sec and all(s["nodes"][0] == s["a"] and s["nodes"][-1] == s["b"] for s in sec)
    assert lay["nets"]["SIG"]["pin_nodes"]["R2.1"] == "SIG@R2.1"
    assert all(g["x1"] is not None for x in sec for g in x["segments"]) and sec[0]["segments"]
    assert m["summary"]["copper_warnings"] == []  # fully routed, every zone filled
    off = _wait(call, call("/api/app/run", {"test": "transient", "params": {"layout": "off"}})["id"])
    assert off["summary"]["layout"] is None
    e = _wait(call, call("/api/app/run", {"test": "layout_effect", "params": {"layout": "traces+power"}})["id"])
    assert e["status"] == "done", e.get("error")
    s = e["summary"]
    assert "SIG" in s["modelled"] and s["pins"] and s["pins"][0]["net"] == "SIG"
    # a 2:1 divider held at DC: a few mm of copper moves it by microvolts
    assert all(p["max_dV"] < 1e-3 for p in s["pins"])
    assert s["chart"]["series"].keys() == {"ideal wires", "board copper"}
    r = call("/api/app/report", {"id": e["id"]})
    assert "Signal pins" in r["html"] and "SIG" in r["html"]
    bad = _wait(call, call("/api/app/run", {"test": "transient", "params": {"layout": "sideways"}})["id"])
    assert "choose project, off, traces" in bad["error"]


def test_board_view_before_a_run_and_trace_map(app):
    """Stage H: a board shown on its own, and each track's Z0, delay and resistance."""
    import time

    from quirket.io.kicad_pcb import read_pcb
    from quirket.layout.stackup import Stackup, cross_section, line_params
    from quirket.viewer.layoutview import load_lines, track_row

    call, tmp, _ = app
    ws = _mini_ws(tmp)
    pcb_path = ws / "kicad" / "mini.kicad_pcb"
    assert "not a .kicad_pcb" in call("/api/load", {"path": str(ws / "quirket.toml"), "board": True})["error"]
    call("/api/load", {"path": str(pcb_path), "board": True})
    for _ in range(100):
        if call("/api/status")["state"] == "ready":
            break
        time.sleep(0.05)
    info = call("/api/info")
    assert info["meta"]["board_only"] and info["has_pcb"] and {n["name"] for n in info["nets"]} <= {"GND"}
    board = call("/api/board")
    for _ in range(600):
        m = call("/api/tracemap")
        if m["state"] != "running":
            break
        time.sleep(0.1)
    assert m["state"] == "done", m
    assert len(m["tracks"]) == len(board["tracks"])
    pcb = read_pcb(pcb_path)
    st = Stackup.from_pcb(pcb)
    cache = load_lines(ws, st)  # solved cross-sections land in the project's line cache
    assert cache
    # the page's numbers are the solver's, unit for unit (ps/mm, mohm/mm)
    for i, t in enumerate(pcb.tracks):
        row = m["tracks"][i]
        if not t.net:
            assert row is None
            continue
        from quirket.layout.graph import Segment

        lp = line_params(st, cross_section(pcb, st, Segment(t.net, t.layer, t.width, "", "", t.length,
                                                            t.x1, t.y1, t.x2, t.y2, t.mid)), cache)
        assert row == track_row(pcb, st, t, cache)
        if lp is not None:
            assert row["z0"] == pytest.approx(lp.z0, abs=0.006)
            assert row["td"] == pytest.approx(lp.delay * 1e9, abs=6e-4)
            assert row["r"] == pytest.approx(lp.r_dc, abs=6e-4)
    assert m["range"]["z0"] is not None


def test_python_board_blocks_take_their_footprint_positions(tmp_path, monkeypatch):
    """A Python board whose parameter names a PCB folder: blocks named after a footprint (or a
    unit of one, R2A) take its position; blocks without one (line sections) stay unplaced."""
    import shutil

    from quirket.app.model import project_model, ref_of

    assert ref_of("U201A", {"U201": 0}) == "U201" and ref_of("U1_sw", {"U1": 0}) == "U1"
    assert ref_of("T1_net_0", {"T1": 0}) == "T1" and ref_of("TL_A", {"T1": 0}) is None
    shutil.copytree(Path(__file__).parent / "fixtures" / "kicad_mini", tmp_path / "pcb")
    (tmp_path / "pyboard_mod.py").write_text(
        "from quirket import Circuit\nfrom quirket.blocks import Resistor\n"
        "def build(c, board=''):\n"
        "    c.add(Resistor('R1', 'A', 'B', 1.0))\n"
        "    c.add(Resistor('TL_x', 'B', 'C', 1.0))\n"
        "    c.add(Resistor('R2A', 'C', 'GND', 1.0))\n"
        "    return {'P1': {'1': 'A'}}\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "quirket.toml").write_text(
        '[[board]]\nname = "py"\nblock = "pyboard_mod:build"\nparams = { board = "pcb" }\n')
    m = project_model(tmp_path)
    b = m["boards"][0]
    assert b["pcb"].endswith("mini.kicad_pcb")
    at = {a["ref"]: a for a in b["parts"]}
    assert at["R1"]["footprint_ref"] == "R1" and at["R1"]["pcb"][:2] == [10.0, 20.0]
    assert at["R2A"]["footprint_ref"] == "R2" and at["TL_x"]["pcb"] is None
    # a Python board's blocks are components like a schematic's parts, each with a type
    assert {a["type"] for a in b["parts"]} == {"resistor"} and at["R1"]["kind"] == "passive"
    # a footprint the code leaves out is still a component of the board: on the PCB, no model
    (tmp_path / "pyboard_half.py").write_text(
        "from quirket.blocks import Resistor\n"
        "def build(c, board=''):\n"
        "    c.add(Resistor('R1', 'A', 'GND', 1.0))\n"
        "    return {'P1': {'1': 'A'}}\n")
    (tmp_path / "quirket.toml").write_text(
        '[[board]]\nname = "py"\nblock = "pyboard_half:build"\nparams = { board = "pcb" }\n')
    at = {a["ref"]: a for a in project_model(tmp_path)["boards"][0]["parts"]}
    assert set(at) == {"R1", "R2"} and at["R1"]["origin"] == "code"
    r2 = at["R2"]
    assert (r2["origin"], r2["kind"], r2["type"], r2["blocks"]) == ("pcb", "needs", "resistor", [])
    assert r2["pcb"] is not None and r2["footprint_ref"] == "R2"


def test_pcb_drawing_for_the_board_view():
    """The board view's PCB layer: outline, tracks and pads of a board's own PCB, in board mm."""
    from quirket.app.model import pcb_drawing, project_model, supply_nets

    d = pcb_drawing(Path(__file__).parent / "fixtures" / "kicad_mini" / "mini.kicad_pcb")
    assert d["copper"] == ["F.Cu", "B.Cu"] and len(d["outline"]) == 4
    assert {p["ref"] for p in d["pads"]} == {"R1", "R2"} and len(d["tracks"]) == 2
    assert len(d["tracks"][1]["p"]) == 6  # the arc keeps its mid point
    # positions: the box round the pads' copper (rotation included), the side and the angle
    from quirket.app.model import pcb_positions

    pos = pcb_positions(Path(__file__).parent / "fixtures" / "kicad_mini" / "mini.kicad_pcb")
    assert pos["R1"] == pytest.approx([10.0, 20.0, 2.4, 0.95, 0, 0.0])
    assert pos["R2"][4:] == [0, 90.0] and pos["R2"][3] > pos["R2"][2]  # turned 90 degrees: tall
    b = project_model(REVC)["boards"][0]
    assert b["rails"] == supply_nets(b["parts"]) and "VCC_FAR" in b["rails"]


def test_footprint_body_from_courtyard(tmp_path):
    """The box of a footprint is its courtyard (rotated with it) when the PCB has one."""
    from quirket.app.model import pcb_positions

    src = (Path(__file__).parent / "fixtures" / "kicad_mini" / "mini.kicad_pcb").read_text()
    src = src.replace('(fp_text value "1k" (at 0 1.5) (layer "F.Fab"))',
                      '(fp_text value "1k" (at 0 1.5) (layer "F.Fab")) (fp_rect (start -1.5 -0.7) (end 1.5 0.7) (layer "F.CrtYd") (width 0.05))')
    src = src.replace('(property "Value" "2k")', '(property "Value" "2k") (fp_line (start -1 -1) (end 6 1) (layer "F.CrtYd") (width 0.05))')
    (tmp_path / "b.kicad_pcb").write_text(src)
    pos = pcb_positions(tmp_path / "b.kicad_pcb")
    assert pos["R1"][:4] == pytest.approx([10.0, 20.0, 3.0, 1.4])
    assert pos["R2"][2:4] == pytest.approx([2.0, 7.0])  # turned 90 degrees: the 7 x 2 box stands up


SW_NET = """(export (version "E")
  (components
    (comp (ref "U1") (value "QPC6044"))
    (comp (ref "U2") (value "SN74LVC2G17DCKR"))
    (comp (ref "R1") (value "100k")) (comp (ref "R2") (value "100k"))
    (comp (ref "R3") (value "50")) (comp (ref "R4") (value "50")) (comp (ref "R5") (value "50")))
  (nets
    (net (code "1") (name "/RFC") (node (ref "U1") (pin "22")))
    (net (code "2") (name "/A1") (node (ref "U1") (pin "14")))
    (net (code "3") (name "/A2") (node (ref "U1") (pin "11")) (node (ref "R3") (pin "1")))
    (net (code "4") (name "/A3") (node (ref "U1") (pin "8")) (node (ref "R4") (pin "1")))
    (net (code "5") (name "/A4") (node (ref "U1") (pin "5")) (node (ref "R5") (pin "1")))
    (net (code "6") (name "/V1") (node (ref "U1") (pin "17")) (node (ref "U2") (pin "6")))
    (net (code "7") (name "/V2") (node (ref "U1") (pin "18")) (node (ref "U2") (pin "4")))
    (net (code "8") (name "/BAND0") (node (ref "U2") (pin "1")) (node (ref "R1") (pin "1")))
    (net (code "9") (name "/BAND1") (node (ref "U2") (pin "3")) (node (ref "R2") (pin "1")))
    (net (code "10") (name "+3V3") (node (ref "U2") (pin "5")))
    (net (code "11") (name "GND") (node (ref "U1") (pin "19")) (node (ref "U2") (pin "2"))
      (node (ref "R1") (pin "2")) (node (ref "R2") (pin "2")) (node (ref "R3") (pin "2"))
      (node (ref "R4") (pin "2")) (node (ref "R5") (pin "2")))))
"""


def test_sparams_in_the_state_a_test_bench_sets(tmp_path):
    """A frequency-domain test picks a test bench: the board runs in time under the bench's
    drives until it settles, the Schmitt buffers drive the switch's controls, and the switch
    keeps that state. Reference: QPC6044 Rev. J insertion loss at 450 MHz (0.87 dB) on the throw
    the truth table picks, isolation (66 dB) on another with the rest in 50 ohm; tolerance
    0.01 dB."""
    from quirket.app.runs import run_sparams

    (tmp_path / "sw.net").write_text(SW_NET)
    (tmp_path / "quirket.toml").write_text(
        '[board]\nname = "sw"\nnetlist = "sw.net"\n\n'
        '[[supply]]\nname = "V"\nnet = "+3V3"\nvolts = 3.3\n\n'
        '[bench.rf1]\nsettle = 2e-6\ndrive = {BAND0 = 3.3, BAND1 = 0}\n\n'
        '[bench.rf2]\nsettle = 2e-6\n[bench.rf2.drive]\nBAND0 = 0\n'
        'BAND1 = {pwl = [[0, 0], [0.5e-6, 0], [0.6e-6, 3.3]]}\n')

    def s21(bench, port):
        out = tmp_path / f"o{bench}{port}"
        out.mkdir(exist_ok=True)
        r = run_sparams(tmp_path / "quirket.toml", out, {
            "ports": f"RFC, {port}", "f_start": "4.5e8", "f_stop": "4.6e8", "points": "2",
            "bench": bench})["summary"]
        return r["db"]["S21"][0], r.get("state", {})

    il, state = s21("rf1", "A1")  # (V1, V2) = (1, 0): RF1
    assert abs(il + 0.87) < 0.01 and state["U1"] == "(1, 1, 1.0)"
    iso, _ = s21("rf2", "A1")  # RF2 on (its control rises at 0.6 us): A1 isolated
    assert abs(iso + 66) < 0.01
    off, state = s21("", "A1")  # no bench: power-on, all off
    assert off < -60 and state == {}
    with pytest.raises(ValueError, match="no bench 'rf3'"):
        s21("rf3", "A1")
    with pytest.raises(ValueError, match="test benches"):
        run_sparams(tmp_path / "quirket.toml", tmp_path, {"ports": "RFC, A1",
                                                          "conditions": "BAND0=3.3"})


def test_unfilled_zones_are_shown_and_qualify_copper_results(app):
    """A zone the PCB file has not filled: the board lists it, and a run on board copper says
    its copper is missing, in the summary and the report. Reference: the zone added; exact."""
    call, tmp, _ = app
    ws = _mini_ws(tmp)
    pcb = ws / "kicad" / "mini.kicad_pcb"
    text = pcb.read_text().rstrip()
    assert text.endswith(")")
    pcb.write_text(text[:-1] + '  (zone (net 3) (net_name "+5V") (layer "F.Cu") (name "rail")\n'
                   '    (fill (thermal_gap 0.5)) (polygon (pts (xy 0 0) (xy 5 0) (xy 5 5) (xy 0 5))))\n)\n')
    call("/api/app/open", {"path": str(ws)})
    b = call("/api/app/model")["boards"][0]
    assert b["unfilled_zones"] == [{"net": "+5V", "layers": ["F.Cu"], "name": "rail"}]
    m = _wait(call, call("/api/app/run", {"test": "transient", "params": {"layout": "traces"}})["id"])
    assert m["status"] == "done", m.get("error")
    assert any(w.startswith("zone rail of +5V on F.Cu") for w in m["summary"]["copper_warnings"])
    assert "incomplete" in call("/api/app/report", {"id": m["id"]})["html"]
    off = _wait(call, call("/api/app/run", {"test": "transient", "params": {"layout": "off"}})["id"])
    assert off["summary"]["copper_warnings"] == []


def test_ports_on_modelled_copper_go_on_the_connector_pin():
    """With [layout], a net has a node per pin: a port named by the net goes on its connector's
    pin; a net without modelled copper is used as named. 0 ohm links touching modelled copper
    stay apart (a jumper resistance) instead of joining nets."""
    from types import SimpleNamespace as NS

    from quirket.io.kicad import Component, Netlist
    from quirket.library import zero_ohm_merges
    from quirket.project import Project

    pr = NS(layout=NS(models={"IN": NS(pin_nodes={("J1", "1"): "IN", ("U1", "2"): "IN@U1.2"}),
                              "MID": NS(pin_nodes={("U1", "3"): "MID@U1.3", ("J9", "1"): "MID@J9.1"})}))
    assert [Project.port_node(pr, n) for n in ("IN", "MID", "OUT")] == ["IN", "MID@J9.1", "OUT"]
    nl = Netlist("x", {"R1": Component("R1", "0R", pins={"1": "/IN", "2": "/A/B"})}, {})
    assert zero_ohm_merges(nl) == {"/A/B": "/IN"}
    assert zero_ohm_merges(nl, apart={"IN"}) == {}


def test_benches_are_edited_from_the_app(tmp_path):
    """The Tests tab writes test benches to quirket.toml: drives as TOML values, removal by an
    empty value, an inline drive table moved to its own table, and the default bench."""
    import tomllib

    from quirket.app.workspace import Workspace

    (tmp_path / "sw.net").write_text(SW_NET)
    (tmp_path / "quirket.toml").write_text(
        '[board]\nname = "sw"\nnetlist = "sw.net"\n\n'
        '[[supply]]\nname = "V"\nnet = "+3V3"\nvolts = 3.3\n\n'
        '[bench.a]\ndrive = {BAND0 = 3.3}\n')
    ws = Workspace(tmp_path / "quirket.toml")
    ws.set_bench("a", {"settle": "1e-6"}, {"BAND1": "{ clock = 1e6, high = 3.3 }"}, default=True)
    cfg = tomllib.loads((tmp_path / "quirket.toml").read_text())
    assert cfg["bench"]["a"]["drive"] == {"BAND0": 3.3, "BAND1": {"clock": 1e6, "high": 3.3}}
    assert cfg["bench"]["a"]["settle"] == 1e-6 and cfg["run"]["bench"] == "a"
    ws.set_bench("a", {}, {"BAND0": ""}, default=False)
    cfg = tomllib.loads((tmp_path / "quirket.toml").read_text())
    assert cfg["bench"]["a"]["drive"] == {"BAND1": {"clock": 1e6, "high": 3.3}}
    assert "bench" not in cfg.get("run", {})
    ws.set_bench("b", {"doc": "RF2"}, {"BAND1": "3.3"})
    m = ws.model()
    assert sorted(m["benches"]["list"]) == ["a", "b"] and m["benches"]["list"]["b"]["doc"] == "RF2"
    for bad in ({"BAND1": "{ clock = 0 }"}, {"BAND1": "3.3 V"}):
        with pytest.raises(ValueError):
            ws.set_bench("c", {}, bad)
    with pytest.raises(ValueError, match="bench name"):
        ws.set_bench("a.b", {}, {})


def test_benches_with_their_tests_are_written_as_text(tmp_path):
    """The Test benches page saves a bench as TOML text in place of the old one (comments and
    the rest of the file kept), renames it with the default following, checks its tests
    against the app's tests, previews its drives as lanes, and deletes it."""
    import tomllib

    from quirket.app.workspace import Workspace, bench_preview, render_bench

    (tmp_path / "sw.net").write_text(SW_NET)
    (tmp_path / "quirket.toml").write_text(
        '# my project\n[board]\nname = "sw"\nnetlist = "sw.net"\n\n'
        '[bench.a]  # the first\ndrive = {BAND0 = 3.3}\n\n[run]\nbench = "a"\n\n'
        '[[supply]]\nname = "V"\nnet = "+3V3"\nvolts = 3.3\n')
    ws = Workspace(tmp_path / "quirket.toml")
    assert ws.bench_text("a").startswith("[bench.a]  # the first")
    spec = {"doc": "low band", "settle": 5e-6,
            "drive": {"BAND0": 3.3, "CLK": {"clock": 1e6, "high": 3.3}},
            "test": [{"type": "sparams", "ports": "J1, J2", "at": [2e-6, 8e-6]},
                     {"type": "transient", "layout": "off"}]}
    text = render_bench("band_L", spec)
    assert tomllib.loads(text)["bench"]["band_L"] == spec
    ws.save_bench_text(text, old="a")
    cfg = ws.config()
    assert list(cfg["bench"]) == ["band_L"] and cfg["run"]["bench"] == "band_L"
    assert cfg["bench"]["band_L"]["test"][0]["at"] == [2e-6, 8e-6]
    raw = (tmp_path / "quirket.toml").read_text()
    assert raw.startswith("# my project") and raw.index("[bench.band_L]") < raw.index("[run]")
    assert ws.benches()["list"]["band_L"]["tests"][1] == {"type": "transient", "layout": "off"}
    for bad, msg in (('[bench.x]\n[[bench.x.test]]\ntype = "nope"\n', "type = 'nope'"),
                     ('[bench.x]\n[[bench.x.test]]\ntype = "sparams"\nportz = "J1"\n', "no setting 'portz'"),
                     ('[bench.x]\n[bench.y]\n', "exactly one"),
                     ('[bench.x.drive]\nN = { clock = 0 }\n', "clock must be > 0")):
        with pytest.raises(ValueError, match=msg):
            ws.save_bench_text(bad)
    with pytest.raises(ValueError, match="already a bench"):
        ws.save_bench_text("[bench.band_L]\n", old="other")
    p = bench_preview(text=text)
    assert p["error"] == "" and p["marks"] == [2e-6, 8e-6] and p["settle"] == 5e-6
    assert [x["net"] for x in p["lanes"]] == ["BAND0", "CLK"] and p["lanes"][1]["pts"][2][1] == 3.3
    assert p["stop"] == pytest.approx(8.8e-6)  # past the last mark
    p2 = bench_preview(spec={"name": "q", "bench": {"drive": {"N": {"bits": "12", "rate": 1}}}})
    assert "bits are 0s and 1s" in p2["error"] and p2["text"].startswith("[bench.q]")
    ws.delete_bench("band_L")
    cfg = ws.config()
    assert "bench" not in cfg and "bench" not in cfg.get("run", {})


def test_one_bench_walks_through_states_marked_in_its_run(tmp_path):
    """One bench steps the switch's controls in time; the S-parameter test marks times in
    that run and gives one result per board state, and flags a switch still switching.
    Reference: QPC6044 Rev. J at 450 MHz, 0.87 dB insertion loss on RF1 (V1, V2 = 1, 0) and
    66 dB isolation RFC to RF1 once RF2 (0, 1) is on; tolerance 0.01 dB. Switching time
    150 ns (p. 3): a time 50 ns after the control edge is mid-switch."""
    from quirket.app.runs import run_sparams

    (tmp_path / "sw.net").write_text(SW_NET)
    (tmp_path / "quirket.toml").write_text(
        '[board]\nname = "sw"\nnetlist = "sw.net"\n\n'
        '[[supply]]\nname = "V"\nnet = "+3V3"\nvolts = 3.3\n\n'
        '[bench.walk.drive]\n'
        'BAND0 = {pwl = [[0, 3.3], [2e-6, 3.3], [2.001e-6, 0]]}\n'
        'BAND1 = {pwl = [[0, 0], [2e-6, 0], [2.001e-6, 3.3]]}\n')
    r = run_sparams(tmp_path / "quirket.toml", tmp_path, {
        "ports": "RFC, A1", "f_start": "4.5e8", "f_stop": "4.6e8", "points": "2",
        "bench": "walk", "at": "1.5e-6, 2.05e-6, 3e-6"})
    st = r["summary"]["states"]
    assert r["summary"]["at"] == [1.5e-6, 2.05e-6, 3e-6] and len(r["files"]) == 3
    assert abs(st[0]["db"]["S21"][0] + 0.87) < 0.01 and st[0]["changing"] == []
    assert st[1]["changing"] == ["U1"]  # 50 ns into the 150 ns switching time
    assert abs(st[2]["db"]["S21"][0] + 66) < 0.01 and st[2]["changing"] == []
    from quirket.app.report import make_report

    page = make_report({"test": "sparams", "status": "done", "summary": r["summary"],
                        "files": r["files"], "id": "x"})
    assert page.count("Board state at") == 3 and "Still switching at this time: U1" in page
    with pytest.raises(ValueError, match="pick a bench"):
        run_sparams(tmp_path / "quirket.toml", tmp_path, {"ports": "RFC, A1", "at": "1e-6"})
    r0 = run_sparams(tmp_path / "quirket.toml", tmp_path, {
        "ports": "RFC, A1", "f_start": "4.5e8", "f_stop": "4.6e8", "points": "2",
        "bench": "walk", "at": "0", "layout": "off"})["summary"]
    assert r0["t_s"] == 0.0 and r0["db"]["S21"][0] < -60  # at t = 0 the switch is all off
    from quirket.app.runs import Runs

    with pytest.raises(ValueError, match="has no setting 'copper'"):
        Runs().start(tmp_path / "quirket.toml", "sparams", {"ports": "RFC, A1", "copper": "on"})


CHAIN_NET = """(export (version "E")
  (components
    (comp (ref "J1") (value "SMA") (footprint "x"))
    (comp (ref "U1") (value "FILT") (footprint "x"))
    (comp (ref "U2") (value "AMP") (footprint "x"))
    (comp (ref "J2") (value "SMA") (footprint "x")))
  (nets
    (net (code "1") (name "/IN") (node (ref "J1") (pin "1")) (node (ref "U1") (pin "1")))
    (net (code "2") (name "/MID") (node (ref "U1") (pin "2")) (node (ref "U2") (pin "1")))
    (net (code "3") (name "/OUT") (node (ref "U2") (pin "2")) (node (ref "J2") (pin "1")))
    (net (code "4") (name "GND") (node (ref "U1") (pin "3")) (node (ref "U2") (pin "3")))))
"""


def test_sparams_past_a_parts_data_hold_and_flag(tmp_path):
    """A sweep past one part's data: by default its edge values are held and only the result
    points that depend on them are flagged (and left out of a verification); "error" stops as
    before. Reference: the cascade of the two files (a 1 dB pad to 3 GHz, a 10 dB gain to
    6 GHz): S21 = +9 dB where both have data, tolerance 1e-9 dB."""
    from quirket.app.runs import run_sparams, run_verify_sparams

    (tmp_path / "chain.net").write_text(CHAIN_NET)
    pad, gain = 10 ** (-1 / 20), 10 ** (10 / 20)
    (tmp_path / "u1.s2p").write_text("".join(f"{f} 0 0 {pad} 0 {pad} 0 0 0\n" for f in (1, 2, 3))
                                     .join(["# GHz S RI R 50\n", ""]))
    (tmp_path / "u2.s2p").write_text("".join(f"{f} 0 0 {gain} 0 0 0 0 0\n" for f in (1, 3, 6))
                                     .join(["# GHz S RI R 50\n", ""]))
    (tmp_path / "quirket.toml").write_text(
        '[board]\nname = "chain"\nnetlist = "chain.net"\n\n[blocks]\n'
        'U1 = { touchstone = "u1.s2p", ports = { "1" = "1", "2" = "2" } }\n'
        'U2 = { touchstone = "u2.s2p", ports = { "1" = "1", "2" = "2" } }\n')
    sweep = {"ports": "IN, OUT", "f_start": "1e9", "f_stop": "5e9", "points": "5"}
    s = run_sparams(tmp_path / "quirket.toml", tmp_path, sweep)["summary"]
    assert s["held"] == {"U1": [1e9, 3e9]}
    assert s["unknown"]["S21"] == [False, False, False, True, True]
    assert all(abs(x - 9) < 1e-9 for x in s["db"]["S21"][:3])
    with pytest.raises(ValueError, match="outside"):
        run_sparams(tmp_path / "quirket.toml", tmp_path, {**sweep, "outside": "error"})
    (tmp_path / "ref.s2p").write_text("".join(f"{f} 0 0 {pad * gain} 0 0 0 0 0\n" for f in (1, 2, 3, 4, 5))
                                      .join(["# GHz S RI R 50\n", ""]))
    v = run_verify_sparams(tmp_path / "quirket.toml", tmp_path, {
        "ports": "IN, OUT", "reference": "ref.s2p", "tol_db": "0.01", "terms": "S21"})["summary"]
    s21 = next(r for r in v["rows"] if r["s"] == "S21")
    assert v["pass"] and s21["unknown_points"] == 2 and s21["max_db"] < 1e-9
    from quirket.app.runs import run_ber

    ber = {"ports": "IN, OUT", "band": "4e9, 5e9", "rates": "10e6", "target": "1e-6"}
    b = run_ber(tmp_path / "quirket.toml", tmp_path, ber)["summary"]  # wholly past U1's data
    assert b["held"]["U1"] == [1e9, 3e9] and all(r["unknown_data"] for r in b["rows"])
    with pytest.raises(ValueError, match="outside"):
        run_ber(tmp_path / "quirket.toml", tmp_path, {**ber, "outside": "error"})
