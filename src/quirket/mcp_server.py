"""Quirket as an MCP server: any agent imports a board, lists its tests, runs them and reads the
results, through the same code the CLI and the app use.

    quirket mcp

speaks the Model Context Protocol over standard input and output (JSON-RPC 2.0, one message a
line). Add it to an agent's MCP settings as the command ``quirket`` with the argument ``mcp``
(or ``python -m quirket.mcp_server``). Nothing here knows a board: each tool wraps a general
piece of Quirket (the app's workspace and run library, :mod:`quirket.testing`,
:mod:`quirket.results`, the KiCad cross-check). The guide for agents is the ``guide`` tool and
the ``quirket://guide/...`` resources: a written start (``agent_guide.md``) and reference
topics made from Quirket's own docstrings, so they follow the code.

Trust: as in the app, the gate on a project's own Python is on (:mod:`quirket.trust`). A
project whose folder this user has not trusted runs no Python of its own; the tool says which
folder to trust, and only the user can (``quirket trust FOLDER``, or the app). No tool trusts a
folder, except one ``import_board`` creates itself.

Output: only protocol messages go to standard output. Anything else that writes there while a
tool runs (a print in a project's code, a solver library) goes to standard error.
Decision: vault/Milestones/M7-app/Decisions/App - agent server.md.
"""

from __future__ import annotations

import json
import math
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # newest first
GUIDE_FILE = Path(__file__).with_name("agent_guide.md")
MAX_WAIT = 600.0  # s: the longest a call waits for a run (a client may time out sooner)
INSTRUCTIONS = (
    "Quirket simulates circuit boards at pin level (digital, analog and RF on one timeline). "
    "Call guide first: it explains projects (quirket.toml), tests and result files. Usual path: "
    "describe_project, list_tests, run_test, get_run, read_result.")

_runs = None  # the app's run library (quirket.app.runs.Runs): one run at a time, in its own process


# helpers --------------------------------------------------------------------------------------
def _clean(x):
    """JSON-able: NumPy values to Python, NaN to null, infinities to text, paths to text."""
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, Path):
        return str(x)
    if hasattr(x, "tolist") and not isinstance(x, (str, bytes)):  # NumPy array or scalar
        return _clean(x.tolist())
    if isinstance(x, float):
        return None if math.isnan(x) else ("inf" if x > 0 else "-inf") if math.isinf(x) else x
    if isinstance(x, (str, int, bool)) or x is None:
        return x
    if isinstance(x, complex):
        return {"re": _clean(x.real), "im": _clean(x.imag)}
    return str(x)


def _project(path: str) -> Path:
    """A project's (or system's) quirket.toml from a folder or the file itself."""
    p = Path(str(path)).expanduser()
    if p.is_dir():
        p = p / "quirket.toml"
    if p.suffix != ".toml":
        raise ValueError(f"{path}: give a project folder or its quirket.toml")
    if not p.exists():
        raise ValueError(f"{p} does not exist (import_board makes a workspace's quirket.toml)")
    return p.resolve()


def _library():
    global _runs
    if _runs is None:
        from quirket.app.runs import Runs

        _runs = Runs()
    return _runs


def _floats(xs) -> list:
    return [_clean(float(v)) for v in xs]


def _span(v) -> list:
    import numpy as np

    a = np.asarray(v, dtype=float)
    a = a[np.isfinite(a)]
    return _floats([a.min(), a.max()]) if a.size else [None, None]


def _thin(x, y, points: int):
    """At most about ``points`` points of a line, its peaks kept (:func:`quirket.testing.thin`)."""
    import numpy as np

    from quirket.testing import thin

    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    return thin(x, y, max(4, int(points)))


def _compact(x, depth=0):
    """A long list of numbers as its length, ends and range, so a summary stays readable."""
    if isinstance(x, dict):
        return {k: _compact(v, depth + 1) for k, v in x.items()}
    if isinstance(x, list):
        if len(x) > 40 and all(isinstance(v, (int, float)) or v is None for v in x):
            nums = [v for v in x if isinstance(v, (int, float))]
            return {"n": len(x), "first": x[:3], "last": x[-3:],
                    "range": [min(nums), max(nums)] if nums else None, "cut": True}
        if len(x) > 60:
            return [_compact(v, depth + 1) for v in x[:20]] + [f"... {len(x) - 20} more"]
        return [_compact(v, depth + 1) for v in x]
    return x


def _item_brief(i: dict) -> dict:
    """One result of a user test (number, check, table, curve, note), in short."""
    if i.get("kind") == "curve":
        return {"kind": "curve", "name": i["name"], "x": i.get("x", ""), "y": i.get("y", ""),
                "series": {k: {"points": len(xy[0]), "x_range": _span(xy[0]), "y_range": _span(xy[1]),
                               "y_last": _clean(xy[1][-1]) if xy[1] else None}
                           for k, xy in i.get("series", {}).items()}}
    if i.get("kind") == "table":
        rows = i.get("rows", [])
        return {"kind": "table", "name": i["name"], "columns": i.get("columns", []),
                "rows": rows[:10], "n_rows": len(rows)}
    return i


def _run_brief(man: dict, full: bool = True) -> dict:
    """A run's manifest for an agent: everything but long data (read it with get_run's item)."""
    keep = ("id", "test", "title", "status", "params", "started", "seconds", "quirket", "error",
            "trust", "line", "dir", "files", "progress", "elapsed")
    out = {k: man[k] for k in keep if k in man}
    summ = man.get("summary")
    if isinstance(summ, dict):
        if "pass" in summ:
            out["pass"] = summ["pass"]
        if full:
            s = {k: v for k, v in summ.items() if k != "results"}
            if "results" in summ:
                s["results"] = [_item_brief(i) for i in summ["results"]]
            out["summary"] = _compact(s)
    if full:  # a built-in test's own fields (the app's runners return more than a summary)
        extra = {k: v for k, v in man.items() if k not in keep and k not in ("summary", "t0", "project")}
        if extra:
            out["details"] = _compact(extra)
        log = Path(man.get("dir", "")) / "run.log"
        if man.get("status") == "failed" and man.get("dir") and log.exists():
            out["log_tail"] = log.read_text(encoding="utf-8", errors="replace")[-3000:]
    return out


# the guide ------------------------------------------------------------------------------------
def _doc(obj) -> str:
    import inspect

    return inspect.cleandoc(obj.__doc__ or "")


def _methods(cls, title: str) -> str:
    import inspect

    lines = [f"### {title}"]
    for name, fn in inspect.getmembers(cls, inspect.isfunction):
        if name.startswith("_"):
            continue
        sig = str(inspect.signature(fn)).replace("(self, ", "(").replace("(self)", "()")
        lines.append(f"- `{name}{sig}`: {' '.join(_doc(fn).split()) or '(no description)'}")
    return "\n".join(lines)


def _topic_text(topic: str) -> str:
    """Reference topics, made from the docstrings of the code that reads the files."""
    if topic == "cli":
        from quirket import cli

        return "# The quirket command line\n\n" + _doc(cli)
    if topic == "project":
        from quirket import project

        return ("# quirket.toml: one board\n\n" + _doc(project) + "\n\n## [blocks]: a part's model\n\n"
                + _doc(project.project_block_rules))
    if topic == "benches":
        from quirket import bench

        return "# Test benches ([bench.NAME] in quirket.toml)\n\n" + _doc(bench)
    if topic == "systems":
        from quirket import system

        return "# Systems of boards ([[board]] and [[link]] in quirket.toml)\n\n" + _doc(system)
    if topic == "tests":
        from quirket import testing
        from quirket.app.runs import TESTS

        built = "\n".join(f"- `{k}` ({v['title']}): {v['doc']} Settings: {', '.join(v['params'])}."
                          for k, v in TESTS.items())
        return ("# Tests\n\n" + _doc(testing) + "\n\n" + _methods(testing.Test, "What a test gets as `t`")
                + "\n\n" + _methods(testing.Board, "What `t.run()` gives back")
                + "\n\n### Tests every project has\n" + built)
    if topic == "checks":
        from quirket import pdn, phasenoise, si, spectrum
        from quirket.core import mtline
        from quirket.layout import cavity

        parts = [("Phase noise and jitter (quirket.phasenoise)", phasenoise),
                 ("Spectra, ACLR and emission masks (quirket.spectrum)", spectrum),
                 ("Timing and eye masks (quirket.si)", si),
                 ("PDN impedance (quirket.pdn)", pdn),
                 ("Planes as cavities ([layout] plane_ac, quirket.layout.cavity)", cavity),
                 ("Coupled lines (CoupledLines block, quirket.core.mtline)", mtline)]
        return ("# Design-review checks for project tests\n\nEach check gives a report with "
                "`passed`, `summary()` and `curves()`; in a project test, `t.report(name, "
                "report)` shows its figures, plots and one pass/fail check.\n\n"
                + "\n\n".join(f"## {title}\n\n{_doc(mod)}" for title, mod in parts))
    if topic == "results":
        from quirket import results

        return ("# Result files (.qres)\n\n" + _doc(results) + "\n\n"
                + _methods(results.SavedResult, "quirket.results.load(path) gives back"))
    raise ValueError(f"no guide topic {topic!r}; topics: {', '.join(TOPICS)}")


TOPICS = {"start": "How to use Quirket from an agent: projects, tests, runs, result files",
          "cli": "The quirket command line",
          "project": "quirket.toml for one board, and [blocks] (a part's model)",
          "benches": "Test benches: drives, stimulus, part settings for a run",
          "systems": "Systems of boards: [[board]], [[link]]",
          "tests": "Writing a project's own tests (tests/*.py) and the tests every project has",
          "checks": "Checks for tests: phase noise, jitter, ACLR, masks, timing, PDN, planes, coupled lines",
          "results": "Reading a .qres result file from Python"}


def guide(topic: str = "start") -> str:
    topic = (topic or "start").strip()
    if topic == "start":
        return GUIDE_FILE.read_text(encoding="utf-8")
    return _topic_text(topic)


# tools ----------------------------------------------------------------------------------------
TOOLS: dict[str, dict] = {}


def tool(description: str, props: dict | None = None, required=(), name: str = ""):
    def deco(fn):
        TOOLS[name or fn.__name__] = {"fn": fn, "spec": {
            "name": name or fn.__name__, "description": description,
            "inputSchema": {"type": "object", "properties": props or {}, "required": list(required)}}}
        return fn
    return deco


PROJECT = {"type": "string", "description": "A project or workspace folder, or its quirket.toml"}
RUN_ID = {"type": "string", "description": "A run's id (its folder name in the project's runs/)"}


@tool("Quirket's guide for agents. Topic 'start' (default) first; then 'project', 'benches', "
      "'systems', 'tests', 'checks', 'results' or 'cli' for the reference made from Quirket's "
      "own code.",
      {"topic": {"type": "string", "enum": list(TOPICS)}}, name="guide")
def _guide_tool(topic: str = "start"):
    return guide(topic)


@tool("Import a board into a workspace (a system of boards in one quirket.toml), creating the "
      "workspace folder if it does not exist. The source is a project folder or quirket.toml, a "
      ".kicad_pro (or a folder holding one), a .net netlist, a Touchstone .sNp file, or a Python "
      "board as file.py:function or module:function (function(circuit, **params) -> ports). "
      "Nothing is run; describe_project builds it.",
      {"workspace": {"type": "string", "description": "The workspace folder"},
       "source": {"type": "string", "description": "What to import (see above)"},
       "name": {"type": "string", "description": "The board's name in the workspace (optional)"},
       "params": {"type": "object", "description": "A Python board's keyword arguments (optional)"}},
      ("workspace", "source"))
def import_board(workspace: str, source: str, name: str = "", params: dict | None = None):
    from quirket import trust
    from quirket.app.workspace import Workspace

    root = Path(str(workspace)).expanduser()
    if root.suffix == ".toml":
        root = root.parent
    if not root.exists():
        root.mkdir(parents=True)
        trust.add(root)  # made here, holding only the file written next: nobody else's code
    elif not root.is_dir():
        raise ValueError(f"{root} is not a folder")
    ws = Workspace(root)
    entry = ws.add_board(source, name or None)
    if params:
        if "block" not in entry:
            raise ValueError("params are a Python board's arguments; set a project's part "
                             "parameters in its quirket.toml ([params.REF])")
        ws.set_board_params(entry["name"], dict(params))
        entry["params"] = params
    return {"workspace": str(ws.path), "board": entry}


def _part_brief(p: dict) -> dict:
    out = {k: p[k] for k in ("ref", "value", "type", "rule", "flag", "mpn") if p.get(k)}
    out["blocks"] = [b.get("cls", "") + (f" ({b['confidence']})" if b.get("confidence") else "")
                     for b in p.get("blocks", [])]
    if p.get("notes"):
        out["notes"] = p["notes"]
    return out


def _bare_kicad(path: Path) -> dict:
    """A KiCad project or netlist with no quirket.toml: the default mapping, as `quirket import`."""
    from quirket.cli import _board_files
    from quirket.io.kicad import build_circuit, read_netlist, read_project
    from quirket.library import default_rules

    if path.is_dir():
        pros = sorted(path.glob("*.kicad_pro"))
        if len(pros) != 1:
            raise ValueError(f"{path}: no quirket.toml, and not one .kicad_pro to map")
        path = pros[0]
    if not path.exists():
        raise ValueError(f"{path} does not exist")
    src, pcb = _board_files(str(path))
    nl = read_netlist(src) if src.suffix == ".net" else read_project(src)
    _, rows = build_circuit(nl, default_rules())
    parts = [_part_brief({"ref": r.ref, "value": r.value, "rule": r.rule, "flag": r.flag,
                          "notes": r.notes, "blocks": [{"cls": b} for b in r.blocks]}) for r in rows]
    return {"kind": "kicad (no quirket.toml)", "source": str(src), "pcb": str(pcb or ""),
            "parts": parts, "counts": _counts(parts),
            "next": "make a project: a quirket.toml beside it (guide topic 'project'), or import_board"}


def _counts(parts: list[dict]) -> dict:
    silent = [p["ref"] for p in parts if not p.get("blocks") and not p.get("flag")]
    return {"parts": len(parts), "mapped": sum(1 for p in parts if p.get("blocks")),
            "flagged": sum(1 for p in parts if p.get("flag")), "unmapped_without_flag": silent}


@tool("What a project or workspace holds: its boards, each part and the model (block) it maps to "
      "or the flag saying why not, supplies, connector ports, rails, test benches. Builds the "
      "board (runs no simulation). Also takes a bare .kicad_pro or .net (the default mapping). "
      "Give part to get one part's full entry (pins and nets, block parameters).",
      {"project": PROJECT, "part": {"type": "string", "description": "A part reference (optional)"}},
      ("project",))
def describe_project(project: str, part: str = ""):
    p = Path(str(project)).expanduser()
    if p.suffix in (".kicad_pro", ".net") or (p.is_dir() and not (p / "quirket.toml").exists()):
        return _bare_kicad(p)
    from quirket.app.workspace import Workspace

    m = Workspace(_project(project)).model()
    if part:
        hits = [{"board": b["name"], **x} for b in m["boards"] for x in b.get("parts", [])
                if x.get("ref") == part or f"{b['name']}/{x.get('ref')}" == part]
        if not hits:
            raise ValueError(f"no part {part!r}")
        return {"parts": hits}
    boards = []
    for b in m["boards"]:
        parts = [_part_brief(x) for x in b.get("parts", [])]
        boards.append({**{k: b[k] for k in ("name", "kind", "source", "pcb", "supplies", "rails",
                                            "bench", "stop_auto", "fixtures", "stimulus") if b.get(k)},
                       "ports": {r: sorted(pins) if isinstance(pins, dict) else pins
                                 for r, pins in (b.get("ports") or {}).items()},
                       "parts": parts, "counts": _counts(parts)})
    out = {k: m[k] for k in ("kind", "name", "path", "error", "trust", "run") if m.get(k)}
    out["boards"] = boards
    if m.get("links"):
        out["links"] = m["links"]
    bl = m.get("benches") or {}
    out["benches"] = {"default": bl.get("default"),
                      "list": {k: {x: v[x] for x in ("doc", "drive", "settle", "stop", "stimulus", "tests")
                                   if v.get(x) not in (None, "", [], {})}
                               for k, v in (bl.get("list") or {}).items()}}
    return out


@tool("Cross-check a KiCad board's schematic against its .kicad_pcb (parts, pins, nets), as "
      "`quirket check`. clean is false when they differ.",
      {"project": {"type": "string", "description": "A project folder, quirket.toml or .kicad_pro"},
       "pcb": {"type": "string", "description": "The .kicad_pcb (default: the project's)"}},
      ("project",))
def check_pcb(project: str, pcb: str = ""):
    from quirket.cli import _board_files
    from quirket.io.kicad import read_netlist, read_project
    from quirket.io.kicad_pcb import crosscheck, read_pcb

    src, found = _board_files(str(Path(str(project)).expanduser()))
    f = Path(pcb).expanduser() if pcb else found
    if src is None:
        raise ValueError("the project names no schematic or netlist ([board] kicad or netlist)")
    if f is None:
        raise ValueError("no .kicad_pcb beside the project: give pcb")
    nl = read_netlist(src) if src.suffix == ".net" else read_project(src)
    cc = crosscheck(nl, read_pcb(f))
    return {"clean": cc.clean, "report": cc.report()}


@tool("The tests a project can run: the ones every project has (transient, sparams, verify, ...) "
      "and its own (tests/FILE.py:FUNCTION). Each with its settings: label, default, kind, "
      "choices. The 'bench' setting's choices are the project's test benches.",
      {"project": PROJECT}, ("project",))
def list_tests(project: str):
    from quirket.app.runs import all_tests
    from quirket.app.workspace import Workspace

    path = _project(project)
    benches = list((Workspace(path).benches() or {}).get("list", {}))
    out = {}
    for key, t in all_tests(path).items():
        params = {}
        for k, v in t.get("params", {}).items():
            v = dict(v)
            if v.get("choices") == "benches":
                v["choices"] = benches
            params[k] = v
        out[key] = {"title": t.get("title", key), "doc": t.get("doc", ""), "user": bool(t.get("user")),
                    "settings": params, **{k: t[k] for k in ("file", "line", "error") if t.get(k)}}
    return {"tests": out}


def _test_key(path: Path, test: str) -> str:
    from quirket.app.runs import all_tests

    have = all_tests(path)
    if test in have:
        return test
    hits = [k for k in have if k.endswith(":" + test)]
    if len(hits) == 1:
        return hits[0]
    raise ValueError(f"no test {test!r}" + (f" (several match: {', '.join(hits)})" if hits else "")
                     + f"; tests: {', '.join(have)}")


def _wait(path: Path, rid: str, wait: float) -> dict:
    lib = _library()
    end = time.time() + min(max(float(wait or 0), 0.0), MAX_WAIT)
    while True:
        man = lib.get(path, rid)
        if man.get("status") != "running" or time.time() >= end:
            return man
        time.sleep(0.25)


@tool("Run one test on a project, in its own process, saved in the project's runs/ (the app lists "
      "it too). Waits up to wait seconds; a run still going then is read later with get_run. "
      "One run at a time. Settings are text, as a form would give them; 'bench' picks a test "
      "bench.",
      {"project": PROJECT,
       "test": {"type": "string", "description": "A test's key from list_tests, or a project "
                                                 "test's function name"},
       "settings": {"type": "object", "description": "{setting: value} (optional)"},
       "wait": {"type": "number", "description": f"Seconds to wait for the end (default 120, at most {MAX_WAIT:g})"}},
      ("project", "test"))
def run_test(project: str, test: str, settings: dict | None = None, wait: float = 120):
    path = _project(project)
    key = _test_key(path, test)
    params = {str(k): v if isinstance(v, str) else json.dumps(v) if isinstance(v, (list, dict))
              else str(v).lower() if isinstance(v, bool) else f"{v:g}" if isinstance(v, float) else str(v)
              for k, v in (settings or {}).items()}
    man = _library().start(path, key, params)
    return _run_brief(_wait(path, man["id"], wait))


@tool("A run of a project: status, settings, files, and what it found (numbers, checks, tables, "
      "curves and notes, in short: long data is summarised). Give item to get one table or curve "
      "in full (points thins a curve; rows and offset page a table). Waits up to wait seconds "
      "for a run still going.",
      {"project": PROJECT, "run_id": RUN_ID,
       "item": {"type": "string", "description": "A result's name (a table or a curve) (optional)"},
       "points": {"type": "integer", "description": "Points per curve line with item (default 400)"},
       "rows": {"type": "integer", "description": "Table rows with item (default 200)"},
       "offset": {"type": "integer", "description": "First table row with item (default 0)"},
       "wait": {"type": "number", "description": "Seconds to wait for a running run (default 0)"}},
      ("project", "run_id"))
def get_run(project: str, run_id: str, item: str = "", points: int = 400, rows: int = 200,
            offset: int = 0, wait: float = 0):
    path = _project(project)
    man = _wait(path, run_id, wait)
    if not item:
        return _run_brief(man)
    items = (man.get("summary") or {}).get("results", [])
    found = next((i for i in items if i.get("name") == item), None)
    if found is None:
        names = [i.get("name") for i in items if i.get("name")]
        raise ValueError(f"run {run_id} has no result {item!r}; results: {', '.join(names)}")
    if found.get("kind") == "curve":
        series = {}
        for k, (xs, ys) in found.get("series", {}).items():
            x, y = _thin(xs, ys, points)
            series[k] = {"x": _floats(x), "y": _floats(y), "points_saved": len(xs)}
        return {**{k: v for k, v in found.items() if k != "series"}, "series": series}
    if found.get("kind") == "table":
        all_rows = found.get("rows", [])
        return {**{k: v for k, v in found.items() if k != "rows"}, "n_rows": len(all_rows),
                "offset": offset, "rows": all_rows[offset:offset + max(1, int(rows))]}
    return found


@tool("The runs saved in a project's runs/ folder, newest first: id, test, status, pass, "
      "settings, when.",
      {"project": PROJECT, "limit": {"type": "integer", "description": "How many (default 20)"},
       "test": {"type": "string", "description": "Only runs of this test (optional)"}},
      ("project",))
def list_runs(project: str, limit: int = 20, test: str = ""):
    path = _project(project)
    runs = _library().library(path)
    if test:
        runs = [r for r in runs if r.get("test") == test or str(r.get("test", "")).endswith(":" + test)]
    return {"total": len(runs), "runs": [_run_brief(r, full=False) for r in runs[:max(1, int(limit))]]}


@tool("Stop a run this server started that is still going.",
      {"project": PROJECT, "run_id": RUN_ID}, ("project", "run_id"))
def cancel_run(project: str, run_id: str):
    _project(project)
    return _library().cancel(run_id)


def _result_file(path: str, project: str, run_id: str) -> Path:
    if path:
        f = Path(path).expanduser()
    elif project and run_id:
        man = _library().get(_project(project), run_id)
        f = Path(man["dir"]) / "result.qres"
    else:
        raise ValueError("give path (a .qres file), or project and run_id")
    if not f.exists():
        raise ValueError(f"{f} does not exist" + (" (this run saved no result file)" if run_id else ""))
    return f.resolve()


def _window(t, y, t0, t1):
    import numpy as np

    t, y = np.asarray(t, dtype=float), np.asarray(y, dtype=float)
    k = np.ones(t.shape, bool)
    if t0 is not None:
        k &= t >= float(t0)
    if t1 is not None:
        k &= t <= float(t1)
    return t[k], y[k]


def _stats(y) -> dict:
    import numpy as np

    y = np.asarray(y, dtype=float)
    f = y[np.isfinite(y)]
    if not f.size:
        return {"n": int(y.size)}
    return {"n": int(y.size), "min": _clean(f.min()), "max": _clean(f.max()), "mean": _clean(f.mean()),
            "rms": _clean(float(np.sqrt(np.mean(f * f)))), "first": _clean(y[0]), "last": _clean(y[-1])}


@tool("Read a saved result (.qres): with no signals, what it holds (run length, analog and "
      "digital nets, source currents, extra series, RF data); with signals, each one's range, "
      "mean, rms and end values over a time window and its samples thinned to about points. "
      "A signal is a net name (its voltage), i:SOURCE (a supply's current), d:NET (a digital "
      "net's level changes) or s:NAME (an extra series). Give path, or project and run_id.",
      {"path": {"type": "string", "description": "A .qres file (optional)"},
       "project": PROJECT, "run_id": RUN_ID,
       "signals": {"type": "array", "items": {"type": "string"}},
       "t_start": {"type": "number", "description": "Window start, s (optional)"},
       "t_stop": {"type": "number", "description": "Window end, s (optional)"},
       "points": {"type": "integer", "description": "Samples per signal (default 200; 0: stats only)"},
       "match": {"type": "string", "description": "Only list nets containing this text (optional)"}})
def read_result(path: str = "", project: str = "", run_id: str = "", signals: list | None = None,
                t_start: float | None = None, t_stop: float | None = None, points: int = 200,
                match: str = ""):
    from quirket.results import load

    f = _result_file(path, project, run_id)
    r = load(f)
    if not signals:
        analog = [n for n in r.info["analog"] if not n.startswith("#")]
        digital = [n for n in r.info["digital"] if r.is_digital(n)]
        if match:
            analog = [n for n in analog if match.lower() in n.lower()]
            digital = [n for n in digital if match.lower() in n.lower()]
        meta = {k: v for k, v in r.meta.items() if len(json.dumps(_clean(v))) < 400}
        return {"file": str(f), "stop": r.stop, "time_points": len(r.t),
                "analog_nets": {"total": len(analog), "names": analog[:400]},
                "digital_nets": {"total": len(digital), "names": digital[:400]},
                "currents": [n[3:] for n in r.info["analog"] if n.startswith("#i:")],
                "series": {k: u for k, (_w, u) in r.series.items()},
                "transactions": list(r.info.get("transactions", {})),
                "rf": r.rf is not None, "carrier_f0": r.f0, "blocks": len(r.blocks),
                "meta": _compact(_clean(meta))}
    out = {}
    for s in signals:
        s = str(s)
        try:
            if s.startswith("d:"):
                if not r.is_digital(s[2:]):
                    raise KeyError(f"digital net {s[2:]!r} was not recorded")
                ev = [(t, v) for t, v in r.d(s[2:]).events
                      if (t_start is None or t >= t_start) and (t_stop is None or t <= t_stop)]
                n = max(int(points), 0)
                out[s] = {"changes": len(ev), "events": [[_clean(t), str(v)] for t, v in ev[:n]],
                          **({"cut": True} if len(ev) > n else {})}
                continue
            if s.startswith("i:"):
                w = r.i(s[2:])
            elif s.startswith("s:"):
                if s[2:] not in r.series:
                    raise KeyError(f"no series {s[2:]!r}")
                w = r.series[s[2:]][0]
            else:
                w = r.v(s)
            t, y = _window(w.t, w.y, t_start, t_stop)
            entry = _stats(y)
            if points and len(t):
                tt, yy = _thin(t, y, points)
                entry["t"], entry["y"] = _floats(tt), _floats(yy)
            out[s] = entry
        except KeyError as e:
            out[s] = {"error": str(e.args[0]) if e.args else str(e)}
    return {"file": str(f), "signals": out}


# protocol -------------------------------------------------------------------------------------
class Server:
    """One MCP session over a pair of byte streams (standard input and output in use)."""

    def __init__(self, inp, out):
        self.inp, self.out = inp, out
        self._lock = threading.Lock()
        self._calls: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._work, daemon=True)
        self._worker.start()

    def _work(self) -> None:
        """Tool calls one after another, in the order they came (a call may build on the last
        one's files); the reading loop meanwhile answers pings and listings."""
        while True:
            job = self._calls.get()
            if job is None:
                return
            self.call_tool(*job)

    def send(self, msg: dict) -> None:
        data = (json.dumps(msg, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        with self._lock:
            self.out.write(data)
            self.out.flush()

    def reply(self, rid, result=None, error=None) -> None:
        self.send({"jsonrpc": "2.0", "id": rid, **({"error": error} if error else {"result": result})})

    def call_tool(self, rid, params: dict) -> None:
        name = params.get("name")
        entry = TOOLS.get(name)
        if entry is None:
            self.reply(rid, error={"code": -32602, "message": f"unknown tool {name!r}"})
            return
        args = params.get("arguments") or {}
        try:
            res = entry["fn"](**args)
            text = res if isinstance(res, str) else json.dumps(_clean(res), indent=1, ensure_ascii=False)
            self.reply(rid, {"content": [{"type": "text", "text": text}], "isError": False})
        except SystemExit as e:  # a CLI helper giving up: its message, and the server goes on
            self.reply(rid, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        except TypeError as e:  # arguments the tool does not take
            self.reply(rid, {"content": [{"type": "text", "text": f"bad arguments: {e}"}], "isError": True})
        except Exception as e:  # noqa: BLE001 - every failure is the agent's to read
            from quirket.trust import TrustError

            text = f"{type(e).__name__}: {e}"
            if isinstance(e, TrustError):
                text += ("\nThis project's own Python is not trusted on this computer. Ask the user "
                         f"to trust the folder if they want it run: quirket trust \"{e.info().get('folder', '')}\"")
            elif not isinstance(e, (ValueError, KeyError, FileNotFoundError, RuntimeError)):
                traceback.print_exc(file=sys.stderr)
            self.reply(rid, {"content": [{"type": "text", "text": text}], "isError": True})

    def handle(self, msg: dict) -> None:
        method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if method is None:  # a response to a request of ours (we send none) or junk
            return
        if rid is None:  # a notification: initialized, cancelled, ...
            return
        if method == "initialize":
            want = params.get("protocolVersion")
            from quirket.app.runs import quirket_commit

            self.reply(rid, {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                             "capabilities": {"tools": {}, "resources": {}},
                             "serverInfo": {"name": "quirket", "version": quirket_commit()},
                             "instructions": INSTRUCTIONS})
        elif method == "ping":
            self.reply(rid, {})
        elif method == "tools/list":
            self.reply(rid, {"tools": [t["spec"] for t in TOOLS.values()]})
        elif method == "tools/call":
            self._calls.put((rid, params))
        elif method == "resources/list":
            self.reply(rid, {"resources": [{"uri": f"quirket://guide/{k}", "name": f"guide: {k}",
                                            "description": d, "mimeType": "text/markdown"}
                                           for k, d in TOPICS.items()]})
        elif method == "resources/templates/list":
            self.reply(rid, {"resourceTemplates": []})
        elif method == "resources/read":
            uri = str(params.get("uri", ""))
            if not uri.startswith("quirket://guide/"):
                self.reply(rid, error={"code": -32002, "message": f"no resource {uri!r}"})
                return
            try:
                text = guide(uri.rpartition("/")[2])
            except ValueError as e:
                self.reply(rid, error={"code": -32002, "message": str(e)})
                return
            self.reply(rid, {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]})
        elif method in ("prompts/list",):
            self.reply(rid, {"prompts": []})
        else:
            self.reply(rid, error={"code": -32601, "message": f"method {method!r} not found"})

    def serve(self) -> None:
        for line in iter(self.inp.readline, b""):
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
                continue
            for m in msg if isinstance(msg, list) else [msg]:
                if isinstance(m, dict):
                    self.handle(m)
        self._calls.put(None)  # input closed: answer the calls already taken, then stop
        self._worker.join()


def main(argv=None) -> int:
    """Serve on standard input and output, with the gate on project Python."""
    from quirket import trust

    trust.guard(True)
    out = os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())  # stray writes (C libraries) to stderr
    sys.stdout = sys.stderr
    Server(sys.stdin.buffer, out).serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
