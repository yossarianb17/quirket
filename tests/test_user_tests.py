"""Tests a project defines itself: found without running them, a form from their arguments, run in
the app, and one display for whatever they report."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from quirket import testing, trust

NET = '''(export (version "E") (components (comp (ref "R1") (value "1k")) (comp (ref "C1") (value "1n")))
(nets (net (code "1") (name "/IN") (node (ref "R1") (pin "1")))
(net (code "2") (name "/OUT") (node (ref "R1") (pin "2")) (node (ref "C1") (pin "1")))
(net (code "3") (name "GND") (node (ref "C1") (pin "2")))))'''
TOML = '''[board]
name = "rc"
netlist = "b.net"

[bench.low.drive]
IN = 0.0

[bench.step]
stop = 10e-6

[bench.step.drive]
IN = { pwl = [[0, 0], [1e-6, 0], [1.001e-6, 3.3]] }
'''
TEST = '''from pathlib import Path
from typing import Literal

Path(__file__).with_name("RAN").write_text("x")


def rises(t, net="OUT", volts=3.0, points: Literal["few", "many"] = "few", strict=True, count=2):
    """Does the output rise?"""
    board = t.run()
    v = board.v(net)
    t.number("Final", v.y[-1], "V")
    t.curve("Output", {net: v}, x="time (s)", y="V")
    t.table("Both benches", ["bench", "final"], [[b, t.run(bench=b).v(net).y[-1]] for b in ("low", "step")])
    t.number("Broken", float("nan"))
    t.note("count %d strict %s <b>bold</b>" % (count, strict))
    t.file("mine.txt").write_text("hello")
    t.check("Reaches the level", v.y[-1] >= volts, "at the end")


def needs(t, net):
    t.check("ok", True)


def quiet(t):
    pass


def extra(t):
    """A resistor added before the run."""
    from quirket.blocks import Resistor

    def setup(circuit, node):
        circuit.add(Resistor("RX", a=node("OUT"), b="GND", r=1e3))

    t.number("Final", t.run(setup=setup).v("OUT").y[-1], "V")


def _helper(t):
    pass


def not_a_test(x):
    pass
'''


@pytest.fixture
def proj(tmp_path):
    d = tmp_path / "rc"
    (d / "tests").mkdir(parents=True)
    (d / "quirket.toml").write_text(TOML)
    (d / "b.net").write_text(NET)
    (d / "tests" / "out.py").write_text(TEST)
    return d


def run(proj, name, **params):
    out = proj / "out"
    out.mkdir(exist_ok=True)
    return testing.run(proj / "quirket.toml", out, f"tests/out.py:{name}", params)["summary"]


def items(s, kind):
    return [i for i in s["results"] if i["kind"] == kind]


def test_listing_reads_the_files_and_runs_nothing(proj):
    found = testing.find(proj)
    assert set(found) == {f"tests/out.py:{n}" for n in ("rises", "needs", "quiet", "extra")}
    assert not (proj / "tests" / "RAN").exists()
    r = found["tests/out.py:rises"]
    assert r["title"] == "rises" and r["doc"] == "Does the output rise?"
    p = r["params"]
    assert {"bench", "layout"} < set(p)
    assert p["volts"]["default"] == "3" and p["volts"]["kind"] == "float"
    assert set(p["points"]["choices"]) == {"few", "many"} and set(p["strict"]["choices"]) == {"true", "false"}


@pytest.mark.parametrize("code, why", [
    ("def a(t, x=open('f')):\n    pass\n", "plain value"),
    ("def a(t, x=[1]):\n    pass\n", "number, text"),
    ("def a(t, *x):\n    pass\n", "named argument"),
    ("def a(t, bench=''):\n    pass\n", "every test has"),
    ("def a(t:\n", "line 1"),
])
def test_a_test_that_cannot_be_used_says_why(proj, code, why):
    (proj / "tests" / "bad.py").write_text(code)
    found = testing.find(proj)
    bad = [v for k, v in found.items() if k.startswith("tests/bad.py")]
    assert len(bad) == 1 and why in bad[0]["error"]
    assert "tests/out.py:rises" in found  # the others still work


def test_settings_take_the_type_of_their_default(proj):
    spec = testing.find(proj)["tests/out.py:rises"]
    assert testing.values(spec, {"volts": "2.4e0", "count": "3", "strict": "false", "net": ""}) == {
        "volts": 2.4, "count": 3, "strict": False}
    for bad in ({"volts": "lots"}, {"count": "2.5"}, {"points": "some"}, {"strict": "maybe"}, {"count": "inf"}):
        with pytest.raises(ValueError):
            testing.values(spec, bad)
    assert [testing._text(v) for v in (2.4e9, 1e-12, -60.0, 0.1, 1e-5, True)] == ["2.4e9", "1e-12", "-60", "0.1", "1e-5", "true"]
    with pytest.raises(ValueError, match="needs a value"):
        testing.values(testing.find(proj)["tests/out.py:needs"], {})


def test_a_test_runs_the_board_and_reports(proj):
    s = run(proj, "rises", bench="step")
    assert s["pass"] is True and s["bench"] == "step"
    assert items(s, "number")[0]["value"] == pytest.approx(3.3, abs=0.01)
    assert items(s, "number")[1]["value"] is None  # not a number: JSON has no NaN
    assert [r[0] for r in items(s, "table")[0]["rows"]] == ["low", "step"]
    assert items(s, "table")[0]["rows"][0][1] == pytest.approx(0.0, abs=1e-3)
    json.dumps(s, allow_nan=False)
    assert (proj / "out" / "mine.txt").exists() and (proj / "out" / "result.qres").exists()
    assert run(proj, "rises", bench="low")["pass"] is False


def test_blocks_can_be_added_for_a_run(proj):
    assert items(run(proj, "extra", bench="step"), "number")[0]["value"] == pytest.approx(1.65, abs=0.01)


def test_a_test_that_reports_nothing_says_so(proj):
    s = run(proj, "quiet")
    assert "reported nothing" in s["results"][0]["text"] and "pass" not in s


def test_long_curves_are_thinned_and_keep_their_spikes():
    x = np.linspace(0, 1, 100_000)
    y = np.zeros_like(x)
    y[43_210] = 5.0
    xs, ys = testing.thin(x, y)
    assert len(xs) <= testing.MAX_POINTS + 2 and ys.max() == 5.0


def test_report_shows_every_kind_and_escapes_text(proj):
    from quirket.app.report import make_report

    s = run(proj, "rises", bench="step")
    s["results"].append({"kind": "curve", "name": "log", "series": {"a": [[1, 2, 3], [None, 0.1, 0]]},
                         "x": "x", "y": "y", "logx": True, "logy": True})
    html = make_report({"id": "1", "title": "rises", "status": "done", "test": "tests/out.py:rises", "summary": s})
    for want in ("Final: <b>3.3 V</b>", "Reaches the level", "Both benches", "not a number", "<svg", "&lt;b&gt;bold"):
        assert want in html, want
    assert "<b>bold" not in html


@pytest.fixture
def app(proj):
    from quirket.app.api import AppState
    from quirket.viewer import serve

    srv, url = serve(None, open_browser=False, block=False, app=AppState(str(proj)), page="lab.html")
    base = url.rsplit("/", 1)[0]

    def call(path, body=None):
        req = urllib.request.Request(base + "/api/app/" + path,
                                     headers={"X-Quirket": "1", "X-Quirket-Key": trust.key()},
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    yield call, url
    srv.shutdown()


def test_the_app_lists_saves_and_runs_a_projects_test(app, proj):
    call, _ = app
    key = "tests/out.py:rises"
    assert call("tests")[key]["user"] and "transient" in call("tests")
    text = '[bench.step]\nstop = 10e-6\n\n[bench.step.drive]\nIN = 3.3\n\n[[bench.step.test]]\ntype = "%s"\nvolts = 2.0\n'
    assert call("bench_preview", {"text": text % key})["error"] == ""
    assert "nope" in call("bench_preview", {"text": text % "tests/out.py:nope"})["error"]
    assert not call("save_bench", {"text": text % key, "old": "step"}).get("error")
    assert not (proj / "tests" / "RAN").exists()

    assert call("run", {"test": key, "params": {"bench": "step"}})["trust"]["folder"] == str(proj.resolve())
    call("trust", {"folder": str(proj)})
    assert "expected a number" in call("run", {"test": key, "params": {"volts": "lots"}})["error"]
    assert "no setting" in call("run", {"test": key, "params": {"colour": "red"}})["error"]
    r = call("run", {"test": key, "params": {"bench": "step", "volts": "2.0"}})
    for _ in range(400):
        m = call("run?id=" + r["id"])
        if m["status"] != "running":
            break
        time.sleep(0.1)
    assert m["status"] == "done", m
    assert m["summary"]["pass"] is True and "mine.txt" in m["files"]
    assert "Reaches the level" in call("report", {"id": r["id"]})["html"]


def test_settings_without_a_default_can_be_numbers(proj):
    from quirket.testing import read

    (d,) = read("tests/a.py", "def f(t, net, level: float, n: int, on: bool): pass").values()
    assert {k: p["kind"] for k, p in d["params"].items() if "kind" in p} == {
        "net": "str", "level": "float", "n": "int", "on": "bool"}
    ok = {"net": "OUT", "level": "1e3", "n": "2", "on": "true"}
    assert testing.values(d, ok) == {"net": "OUT", "level": 1e3, "n": 2, "on": True}
    for bad in ({"level": "x"}, {"n": ""}, {"on": "maybe"}):
        with pytest.raises(ValueError):
            testing.values(d, {**ok, **bad})


def test_skeletons_are_unfinished_and_name_no_board(proj):
    """The shape of a kind of test: it runs, and the judgement is left to its writer."""
    import ast

    from quirket.app.skeletons import all_

    values = {"net": "OUT", "first": "IN", "second": "OUT", "level": "1.0", "source": "IN", "output": "OUT",
              "start": "1e5", "stop": "1e6", "modulation": "qpsk", "carrier": "1e6", "rate": "1e4",
              "power_dbm": "-60"}
    for s in all_()["skeletons"]:
        code = s["code"].replace("NAME", "mine")
        assert "TODO" in code
        tree = ast.parse(code)
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef))
        assert not fn.args.defaults, s["key"]  # no net, frequency or limit of its own
        calls = {getattr(n.func, "attr", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
        assert "check" not in calls, s["key"]
        (proj / "tests" / "sk.py").write_text(code)
        key = "tests/sk.py:mine"
        params = {k: values[k] for k in testing.find(proj)[key]["params"] if k not in ("bench", "layout")}
        out = proj / ("out_" + s["key"])
        out.mkdir()
        summary = testing.run(proj / "quirket.toml", out, key, {**params, "bench": "step"})["summary"]
        assert "pass" not in summary, s["key"]


def test_the_app_writes_test_files_and_nothing_else(app, proj):
    call, _ = app
    new = {"file": "tests/new.py", "code": "def a(t, level: float):\n    pass\n", "base": None}
    assert call("save_test", new)["trust"]["folder"] == str(proj.resolve())
    assert not (proj / "tests" / "new.py").exists()
    call("trust", {"folder": str(proj)})
    for bad in ("new.py", "tests/../new.py", "tests/a/b.py", "tests/x.txt", "../tests/x.py", "tests/CON:a.py", "tests/a.b.py"):
        for action in ("save_test", "delete_test", "test_check"):
            assert "a test file is" in call(action, {**new, "file": bad})["error"]
        assert "a test file is" in call("test_source?file=" + bad)["error"]
    assert "a" in call("test_check", new)["tests"]["tests/new.py:a"]["title"]
    bad = call("test_check", {**new, "code": "x = 1\ndef a(t:"})["tests"]["tests/new.py"]
    assert bad["line"] == 2 and "line 2" in bad["error"]
    assert not (proj / "tests" / "new.py").exists()  # checking writes nothing

    assert call("save_test", {**new, "code": "def a(t:"})["error"]
    assert call("save_test", new)["file"] == "tests/new.py"
    assert "tests/new.py:a" in call("tests") and call("test_source?file=tests/new.py")["code"] == new["code"]
    assert "already exists" in call("save_test", new)["error"]
    (proj / "tests" / "new.py").write_text("# edited elsewhere\n")
    assert "changed outside" in call("save_test", {**new, "base": new["code"]})["error"]
    assert (proj / "tests" / "new.py").read_text() == "# edited elsewhere\n"
    call("save_test", {**new, "base": "# edited elsewhere\n"})
    call("undo", {})
    assert (proj / "tests" / "new.py").read_text() == "# edited elsewhere\n"
    call("delete_test", {"file": "tests/new.py"})
    assert not (proj / "tests" / "new.py").exists()
    call("undo", {})
    assert (proj / "tests" / "new.py").exists()


def test_a_failed_test_says_which_line(app, proj):
    call, _ = app
    (proj / "tests" / "bad.py").write_text("def a(t):\n    x = 1\n    t.run().v('NOPE')\n")
    call("trust", {"folder": str(proj)})
    r = call("run", {"test": "tests/bad.py:a", "params": {"bench": "step"}})
    for _ in range(400):
        m = call("run?id=" + r["id"])
        if m["status"] != "running":
            break
        time.sleep(0.1)
    assert m["status"] == "failed" and m["line"] == 3
