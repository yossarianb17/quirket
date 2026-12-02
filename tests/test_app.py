"""The app (M7 stages B and C): workspace edits, the /api/app/* endpoints and their guards."""

from __future__ import annotations

import base64
import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REVC = ROOT / "boards" / "rs422_uart_revC"


@pytest.fixture
def app(tmp_path):
    from quirket.app.api import AppState
    from quirket.viewer import serve

    state = AppState()
    srv, url = serve(None, open_browser=False, block=False, app=state, page="lab.html")
    base = url.rsplit("/", 1)[0]

    def call(path, body=None, header=True, host=None):
        h = {"X-Quirket": "1"} if header else {}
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
    for f in ("lab.html", "lab.js", "lab.css", "codemirror.js"):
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
    got = {p["ref"]: p["rule"] for p in project_model(REVC)["boards"][0]["parts"]}
    assert got == want and len(got) == 53


def test_system_view_data_for_revc_system():
    """Stage C data: every link once, ports on both ends, far-end blocks inside their boards."""
    from quirket.app.model import project_model

    m = project_model(ROOT / "examples" / "revc_system")
    assert [b["name"] for b in m["boards"]] == ["shield"] + [f"far{n}" for n in range(1, 9)]
    assert len(m["links"]) == 8 and len({(ln["from"], ln["to"]) for ln in m["links"]}) == 8
    ports = {f"{b['name']}.{p}" for b in m["boards"] for p in b["ports"]}
    assert all(ln["from"] in ports and ln["to"] in ports for ln in m["links"])
    far = m["boards"][1]
    assert {a["name"] for a in far["attached"]} >= {"U1", "U2", "RX", "TX"}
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
    assert set(call("/api/app/tests")) == {"transient", "sparams"}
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
