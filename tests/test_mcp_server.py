"""Quirket as an MCP server: the protocol, each tool on a small project, a Python board imported
into a workspace, the gate on project Python, and standard output kept for the protocol."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from quirket import mcp_server as qm
from quirket import trust

NET = '''(export (version "E") (components (comp (ref "R1") (value "1k")) (comp (ref "C1") (value "1n")))
(nets (net (code "1") (name "/IN") (node (ref "R1") (pin "1")))
(net (code "2") (name "/OUT") (node (ref "R1") (pin "2")) (node (ref "C1") (pin "1")))
(net (code "3") (name "GND") (node (ref "C1") (pin "2")))))'''
TOML = '''[board]
name = "rc"
netlist = "b.net"

[run]
stop = 10e-6

[bench.step]
doc = "a step on IN"
stop = 10e-6

[bench.step.drive]
IN = { pwl = [[0, 0], [1e-6, 0], [1.001e-6, 3.3]] }
'''
TEST = '''def rises(t, net="OUT", volts=3.0):
    """Does the output rise?"""
    v = t.run().v(net)
    t.number("Final", v.y[-1], "V")
    t.curve("Output", {net: v}, x="time (s)", y="V")
    t.table("Points", ["t", "v"], [[float(x), float(y)] for x, y in zip(v.t[:50], v.y[:50])])
    t.check("Reaches the level", v.y[-1] >= volts)
'''
BOARD = '''from quirket.blocks import Resistor, VSource


def divider(c, volts=5.0, r=1e3):
    print("building the divider")       # must not reach the protocol stream
    c.add(VSource("V", p="VCC", n="GND", dc=float(volts)))
    c.add(Resistor("R1", "VCC", "MID", float(r)))
    c.add(Resistor("R2", "MID", "GND", float(r)))
    return {"J1": {"1": "MID", "2": "GND"}}
'''


@pytest.fixture
def proj(tmp_path):
    d = tmp_path / "rc"
    (d / "tests").mkdir(parents=True)
    (d / "quirket.toml").write_text(TOML)
    (d / "b.net").write_text(NET)
    (d / "tests" / "out.py").write_text(TEST)
    return d


def session(*msgs) -> list[dict]:
    """Messages in, replies out (by id), through the server's own stream loop."""
    inp = io.BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in msgs))
    out = io.BytesIO()
    qm.Server(inp, out).serve()
    return [json.loads(x) for x in out.getvalue().splitlines()]


def call(tool_name, **args):
    """A tool through the protocol: its text (JSON when it is), and whether it failed."""
    (r,) = session({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": tool_name, "arguments": args}})
    res = r["result"]
    text = res["content"][0]["text"]
    try:
        return json.loads(text), res["isError"]
    except ValueError:
        return text, res["isError"]


def ok(tool_name, **args):
    data, err = call(tool_name, **args)
    assert not err, data
    return data


def test_protocol_handshake_listing_and_errors():
    r = session({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "nothing/here"},
                {"jsonrpc": "2.0", "id": 4, "method": "ping"},
                {"jsonrpc": "2.0", "id": 5, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    by = {m["id"]: m for m in r}
    assert len(r) == 5  # the notification gets no answer
    init = by[1]["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "quirket"
    assert "tools" in init["capabilities"] and "guide" in init["instructions"]
    names = {t["name"] for t in by[2]["result"]["tools"]}
    assert names == {"guide", "import_board", "describe_project", "check_pcb", "list_tests", "run_test",
                     "get_run", "list_runs", "cancel_run", "read_result"}
    for t in by[2]["result"]["tools"]:
        assert t["description"] and t["inputSchema"]["type"] == "object"
        assert set(t["inputSchema"]["required"]) <= set(t["inputSchema"]["properties"])
    assert by[3]["error"]["code"] == -32601
    assert by[4]["result"] == {}
    assert by[5]["result"]["protocolVersion"] == qm.PROTOCOLS[0]  # one we speak


def test_every_guide_topic_reads_as_a_resource_and_a_tool():
    (lst,) = session({"jsonrpc": "2.0", "id": 1, "method": "resources/list"})
    uris = [x["uri"] for x in lst["result"]["resources"]]
    assert uris == [f"quirket://guide/{k}" for k in qm.TOPICS]
    for uri in uris:
        (r,) = session({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": uri}})
        assert len(r["result"]["contents"][0]["text"]) > 300, uri
    text = ok("guide")
    for word in ("manifest.json", "result.qres", "quirket.toml", "run_test", "quirket trust"):
        assert word in text
    assert "drive" in ok("guide", topic="benches") and "[[link]]" in ok("guide", topic="systems")
    assert "def number" not in ok("guide", topic="tests") and "`number(" in ok("guide", topic="tests")
    checks = ok("guide", topic="checks")
    assert all(k in checks for k in ("aclr(", "jitter", "plane_ac", "CoupledLines", "t.report"))
    assert "`report(" in ok("guide", topic="tests")
    _, err = call("guide", topic="nope")
    assert err


def test_describe_lists_parts_models_and_benches(proj):
    d = ok("describe_project", project=str(proj))
    (b,) = d["boards"]
    refs = {p["ref"]: p for p in b["parts"]}
    assert set(refs) == {"R1", "C1"} and refs["R1"]["blocks"] == ["Resistor"]
    assert b["counts"]["unmapped_without_flag"] == []
    assert d["benches"]["list"]["step"]["doc"] == "a step on IN"
    full = ok("describe_project", project=str(proj / "quirket.toml"), part="C1")
    assert full["parts"][0]["pins"] == {"1": "OUT", "2": "GND"}
    bare = ok("describe_project", project=str(proj / "b.net"))  # no quirket.toml: default mapping
    assert bare["counts"]["parts"] == 2 and "kicad" in bare["kind"]
    _, err = call("describe_project", project=str(proj / "nothing"))
    assert err


def test_list_run_and_read_a_project_test(proj):
    tests = ok("list_tests", project=str(proj))["tests"]
    t = tests["tests/out.py:rises"]
    assert t["user"] and t["doc"] == "Does the output rise?" and t["settings"]["bench"]["choices"] == ["step"]
    assert "transient" in tests and not tests["transient"]["user"]

    run = ok("run_test", project=str(proj), test="rises", settings={"bench": "step", "volts": 3.0}, wait=120)
    assert run["status"] == "done", run
    assert run["pass"] is True and run["params"] == {"bench": "step", "volts": "3"}
    res = {i["name"]: i for i in run["summary"]["results"] if "name" in i}
    assert res["Final"]["value"] == pytest.approx(3.3, rel=1e-2)
    curve = res["Output"]["series"]["OUT"]
    assert curve["points"] > 10 and curve["y_range"][1] == pytest.approx(3.3, rel=1e-2)
    assert len(res["Points"]["rows"]) == 10 and res["Points"]["n_rows"] == 50  # long data in short

    full = ok("get_run", project=str(proj), run_id=run["id"], item="Output", points=40)
    assert len(full["series"]["OUT"]["x"]) <= 44
    page = ok("get_run", project=str(proj), run_id=run["id"], item="Points", rows=5, offset=45)
    assert len(page["rows"]) == 5 and page["n_rows"] == 50
    _, err = call("get_run", project=str(proj), run_id=run["id"], item="Nope")
    assert err

    runs = ok("list_runs", project=str(proj))
    assert runs["total"] == 1 and runs["runs"][0]["id"] == run["id"] and runs["runs"][0]["pass"] is True

    r = ok("read_result", project=str(proj), run_id=run["id"])
    assert "OUT" in r["analog_nets"]["names"] and r["stop"] == pytest.approx(10e-6)
    sig = ok("read_result", project=str(proj), run_id=run["id"], signals=["OUT", "NOPE"],
             t_start=5e-6, points=30)["signals"]
    assert sig["OUT"]["last"] == pytest.approx(3.3, rel=1e-2) and len(sig["OUT"]["t"]) <= 34
    assert min(sig["OUT"]["t"]) >= 5e-6 and "error" in sig["NOPE"]


def test_settings_a_test_does_not_have_are_refused(proj):
    msg, err = call("run_test", project=str(proj), test="rises", settings={"colour": "red"})
    assert err and "colour" in msg
    msg, err = call("run_test", project=str(proj), test="no_such_test")
    assert err and "no test" in msg


def test_import_a_python_board_into_a_new_workspace(tmp_path):
    lib = tmp_path / "mine"
    lib.mkdir()
    (lib / "boards.py").write_text(BOARD)
    ws = tmp_path / "ws"
    r = ok("import_board", workspace=str(ws), source=str(lib / "boards.py") + ":divider",
           params={"volts": 3.0})
    assert r["board"]["name"] == "divider" and r["board"]["block"] == "../mine/boards.py:divider"
    r2 = ok("import_board", workspace=str(ws), source="quirket.boards.rs422_far:far_end", name="far")
    assert r2["board"]["block"] == "quirket.boards.rs422_far:far_end"
    cfg = tomllib.loads((ws / "quirket.toml").read_text())
    assert [b["name"] for b in cfg["board"]] == ["divider", "far"]
    assert cfg["board"][0]["params"] == {"volts": 3.0}
    trust.add(lib)  # the board's own file lives outside the workspace
    d = ok("describe_project", project=str(ws))
    assert d["kind"] == "system" and {b["name"]: b["kind"] for b in d["boards"]} == {"divider": "python", "far": "python"}
    _, err = call("import_board", workspace=str(ws), source=str(lib / "missing.py") + ":x")
    assert err


def test_untrusted_project_python_is_not_run_and_the_message_says_so(proj):
    trust.guard(True)
    msg, err = call("run_test", project=str(proj), test="rises")
    assert err and "quirket trust" in msg and str(proj) in msg
    trust.add(proj)
    assert ok("list_tests", project=str(proj))  # listing reads files, runs nothing


def test_stdout_carries_only_protocol_messages(tmp_path):
    """The real command, with a board whose code prints: each line out is a JSON-RPC message."""
    lib = tmp_path / "ws"
    lib.mkdir()
    (lib / "boards.py").write_text(BOARD)
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "import_board", "arguments": {"workspace": str(lib), "source": "boards.py:divider"}}}]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, "-m", "quirket.cli", "trust", str(lib)], env=env,
                       capture_output=True, text=True, check=True)
    assert "trusted" in p.stdout
    msgs.append({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "describe_project", "arguments": {"project": str(lib)}}})
    p = subprocess.run([sys.executable, "-m", "quirket.cli", "mcp"], input="\n".join(map(json.dumps, msgs)) + "\n",
                       capture_output=True, text=True, env=env, timeout=120, cwd=tmp_path, check=False)
    lines = p.stdout.splitlines()
    replies = {m["id"]: m for m in map(json.loads, lines)}
    assert set(replies) == {1, 2, 3}, p.stderr
    assert not replies[3]["result"]["isError"], replies[3]
    assert "building the divider" in p.stderr and "building the divider" not in p.stdout
    assert Path(lib / "quirket.toml").exists()
