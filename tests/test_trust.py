"""Project Python runs in the app only from folders the user trusts, and only the user's own
pages and programs can use the server."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import pytest

from quirket import trust

BOARD = '''from pathlib import Path

Path(__file__).with_name("RAN").write_text("x")


def board(c, **kw):
    from quirket.blocks import Resistor
    c.add(Resistor("R1", a="A", b="GND", r=1e3))
    return {"J1": {"1": "A"}}


def fixture(c, **kw):
    pass
'''


@pytest.fixture
def proj(tmp_path):
    """A one-board project (a netlist) whose fixture is its own Python."""
    d = tmp_path / "proj"
    d.mkdir()
    (d / "fx.py").write_text(BOARD)
    (d / "b.net").write_text('(export (version "E") (components (comp (ref "R1") (value "1k") '
                             '(footprint "R"))) (nets (net (code "1") (name "/A") (node (ref "R1") (pin "1"))) '
                             '(net (code "2") (name "GND") (node (ref "R1") (pin "2")))))')
    (d / "quirket.toml").write_text('[board]\nname = "b"\nnetlist = "b.net"\n[[fixture]]\ntype = "fx.py:fixture"\n'
                                    '[run]\nstop = 1e-9\n')
    return d


@pytest.fixture
def server():
    from quirket.app.api import AppState
    from quirket.viewer import serve

    srv, url = serve(None, open_browser=False, block=False, app=AppState())

    def call(path, body=None, headers=None):
        h = {"X-Quirket": "1", "X-Quirket-Key": trust.key()} if headers is None else headers
        req = urllib.request.Request(url + path, headers=h,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read()) if e.code == 400 else e.code

    yield call, url
    srv.shutdown()


def test_library_use_has_no_gate(proj):
    from quirket.project import load

    load(proj / "quirket.toml").build()
    assert (proj / "RAN").exists()


def test_opening_a_folder_runs_none_of_its_python(server, proj):
    call, _ = server
    assert "error" not in call("api/app/open", {"path": str(proj)})
    m = call("api/app/model")
    assert m["trust"] == {"folder": str(proj.resolve()), "what": "fx.py"}
    assert not (proj / "RAN").exists()

    # the viewer's Open is behind the same gate
    call("api/load", {"path": str(proj)})
    for _ in range(100):
        st = call("api/status")
        if st["state"] != "running":
            break
        time.sleep(0.05)
    assert st["state"] == "error" and st["trust"]["what"] == "fx.py" and not (proj / "RAN").exists()

    # a run is in another process: that one too
    r = call("api/app/run", {"test": "transient", "params": {}})
    for _ in range(400):
        m = call("api/app/run?id=" + r["id"])
        if m["status"] != "running":
            break
        time.sleep(0.1)
    assert m["status"] == "failed" and m["trust"]["what"] == "fx.py" and not (proj / "RAN").exists()

    assert "trusted" in call("api/app/trust", {"folder": str(proj)})
    m = call("api/app/model")
    assert not m.get("error") and (proj / "RAN").exists()


def test_the_app_does_not_write_python_into_an_untrusted_folder(server, proj):
    call, _ = server
    call("api/app/open", {"path": str(proj)})
    r = call("api/app/save_source", {"file": "fx.py", "code": "x = 1\n"})
    assert r["trust"]["folder"] == str(proj.resolve()) and "RAN" in (proj / "fx.py").read_text()


def test_a_folder_the_app_creates_is_the_users_own(server, tmp_path):
    call, _ = server
    call("api/app/open", {"path": str(tmp_path / "new"), "create": True})
    assert trust.trusted(tmp_path / "new" / "blocks" / "a.py")


def test_trust_does_not_reach_outside_or_into_dropped_files(proj, tmp_path):
    trust.guard()
    trust.add(proj)
    assert trust.trusted(proj / "blocks" / "a.py")
    assert not trust.trusted(tmp_path / "other.py")
    assert not trust.trusted(proj / ".." / "other.py")
    dropped = proj / "imports" / "got" / "a.py"
    dropped.parent.mkdir(parents=True)
    dropped.write_text("")
    assert not trust.trusted(dropped)
    with pytest.raises(trust.TrustError) as e:
        trust.require_file(dropped, proj)
    assert e.value.folder == dropped.parent.resolve()
    trust.add(dropped.parent)
    assert trust.trusted(dropped)


@pytest.mark.parametrize("spec", ["subprocess:Popen", "os:system", "runpy:run_path", "quirket.app.store:write_json",
                                  "quirket.trust:add", "quirket.project:Project"])
def test_untrusted_projects_cannot_name_code_to_call(tmp_path, spec):
    trust.guard()
    with pytest.raises(trust.TrustError):
        trust.load_module_attr(spec, tmp_path)


def test_quirkets_own_blocks_and_boards_need_no_trust(tmp_path):
    trust.guard()
    assert trust.load_module_attr("quirket.blocks:Resistor", tmp_path).__name__ == "Resistor"
    assert callable(trust.load_module_attr("quirket.boards.rs422:channel_board", tmp_path))


def test_whole_drives_and_the_home_folder_cannot_be_trusted(tmp_path):
    from pathlib import Path

    for f in (Path.home(), Path(tmp_path.anchor)):
        with pytest.raises(ValueError, match="far more than one project"):
            trust.add(f)


def test_a_broken_trust_list_trusts_nothing(proj):
    trust.add(proj)
    (trust.home() / "trusted.json").write_text("{not json")
    assert not trust.trusted(proj)


def test_server_needs_the_users_key(server):
    call, url = server
    for h in ({}, {"X-Quirket": "1"}, {"X-Quirket": "1", "X-Quirket-Key": "wrong"},
              {"X-Quirket": "1", "Cookie": "quirket_key=wrong"}):
        assert call("api/app/start", headers=h) == 404
        assert call("api/status", headers=h) == 404
        assert call("api/app/trust", {"folder": "x"}, headers=h) == 404
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(url)
    assert e.value.code == 403
    assert "recent" in call("api/app/start", headers={"X-Quirket": "1", "Cookie": f"quirket_key={trust.key()}"})


def test_start_link_keeps_the_key_in_a_cookie_and_stays_on_this_server(server):
    _, url = server

    class Stop(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            return None

    def go(u):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.build_opener(Stop).open(u)
        return e.value.headers

    h = go(url + f"lab.html?key={trust.key()}&run=3")
    assert h["Location"] == "/lab.html?run=3"
    assert "HttpOnly" in h["Set-Cookie"] and "SameSite=Strict" in h["Set-Cookie"]
    assert go(url + "lab.html?key=wrong")["Set-Cookie"] is None
    assert go(url + "/evil.example/x?key=wrong")["Location"] == "/evil.example/x"


def test_pages_run_only_their_own_scripts(server):
    _, url = server
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"X-Quirket-Key": trust.key()}))
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self';" in csp and "frame-ancestors 'self'" in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_a_run_does_not_import_from_the_folder_the_app_was_started_in(server, proj, monkeypatch):
    call, _ = server
    (proj / "numpy.py").write_text(BOARD)
    (proj / "quirket.toml").write_text('[board]\nname = "b"\nnetlist = "b.net"\n[run]\nstop = 1e-9\n')
    monkeypatch.chdir(proj)
    call("api/app/open", {"path": str(proj)})
    r = call("api/app/run", {"test": "transient", "params": {}})
    for _ in range(400):
        m = call("api/app/run?id=" + r["id"])
        if m["status"] != "running":
            break
        time.sleep(0.1)
    assert m["status"] == "done", m
    assert not (proj / "RAN").exists()
