"""``quirket`` command line.

    quirket import BOARD     map a KiCad project (.kicad_pro/.kicad_sch/.net) and print the report
    quirket check BOARD      schematic vs .kicad_pcb cross-check (exit 1 on differences)
    quirket run SETUP        run a quirket.toml (or its folder), save the result file
                             (--layout [NETS]: routed traces from the .kicad_pcb, off by default)
    quirket view [RESULT]    open the waveform viewer, linked to the board when a PCB is known;
                             RESULT is a .qres or a project (run first); the page can open others
                             (--html OUT writes it as one file to open or share instead)
    quirket app [FOLDER]     open the app: import boards, give parts blocks, link boards, run
    quirket test SETUP [TEST ...] run the project's own tests (tests/file.py:function, or a
                             function name), print what they report; no TEST lists them
                             (--set NAME=VALUE, --bench, --sweep NAME=V1,V2; a NAME of
                             supply.SUPPLY sets a [[supply]]'s volts); saved in the
                             project's runs/ for the app to show, or in -o OUT; independent
                             runs share --jobs N cores (default 1; 'auto' = all but two)
    quirket trust [FOLDER]   let the app and the MCP server run FOLDER's own Python (no FOLDER:
                             list the folders trusted on this computer)
    quirket mcp              serve Quirket to an agent over MCP (stdin/stdout): import boards,
                             list and run tests, read results; see quirket.mcp_server

Exit status: 0 on success, 1 when a check fails or a part is unmapped without a flag, 2 on bad
input. Meant for CI jobs in board repositories as well as for people.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Windows looks for programs in the current folder first; a project's folder must not supply them
os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "1")
for _k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):  # see quirket.parallel
    os.environ.setdefault(_k, "1")


def _board_files(arg: str):
    p = Path(arg)
    if p.is_dir():
        toml = p / "quirket.toml"
        if toml.exists():
            from quirket.project import load

            pr = load(toml)
            return pr.file("kicad") or pr.file("netlist"), pr.file("pcb")
        pros = sorted(p.glob("*.kicad_pro"))
        if len(pros) != 1:
            raise SystemExit(f"{p}: expected one .kicad_pro or a quirket.toml")
        p = pros[0]
    pcb = p.with_suffix(".kicad_pcb")
    return p, pcb if pcb.exists() else None


def cmd_import(a) -> int:
    from quirket.io.kicad import build_circuit, read_netlist, read_project, report_table
    from quirket.library import default_rules

    b = Path(a.board)
    toml = b / "quirket.toml" if b.is_dir() else b if b.suffix == ".toml" else None
    if toml is not None and toml.exists():  # a project: its own [blocks] and [params] apply
        from quirket.project import load

        pr = load(toml)
        pr.build()
        rows = [x[1] if isinstance(x, tuple) else x for x in pr.rows]
    else:
        src, _ = _board_files(a.board)
        nl = read_netlist(src) if src.suffix == ".net" else read_project(src)
        _, rows = build_circuit(nl, default_rules())
    print(report_table(rows))
    sheets = getattr(pr, "notes", {}).get("sheets", {}) if toml is not None and toml.exists() else {}
    if sheets:
        print("\nNotes on the schematic (text in no field: windings, bias points, measurements):")
        for sheet, notes in sorted(sheets.items()):
            for text, ref in notes:
                print(f"  {sheet}: {text!r}" + (f" (beside {ref})" if ref else ""))
    mapped = sum(1 for r in rows if r.blocks)
    silent = [r.ref for r in rows if not r.blocks and not r.flag]
    print(f"\n{len(rows)} parts: {mapped} mapped, {len(rows) - mapped} flagged"
          + (f", UNMAPPED WITHOUT A FLAG: {', '.join(silent)}" if silent else ""))
    return 1 if silent else 0


def cmd_check(a) -> int:
    from quirket.io.kicad import read_netlist, read_project
    from quirket.io.kicad_pcb import crosscheck, read_pcb

    src, pcb = _board_files(a.board)
    if a.pcb:
        pcb = Path(a.pcb)
    if pcb is None:
        print("no .kicad_pcb found next to the project (use --pcb)", file=sys.stderr)
        return 2
    nl = read_netlist(src) if src.suffix == ".net" else read_project(src)
    cc = crosscheck(nl, read_pcb(pcb))
    print(cc.report())
    return 0 if cc.clean else 1


def cmd_run(a) -> int:
    from quirket.project import load

    pr = load(a.setup)
    if a.layout is not None:
        nets = [n for n in a.layout.split(",") if n]
        pr.layout_override = {**pr.config.get("layout", {}), "nets": nets} if nets else {}
    out = Path(a.out) if a.out else pr.root / "runs" / (pr.root.name + ".qres")
    out.parent.mkdir(parents=True, exist_ok=True)
    circuit, r = pr.run(save_to=out)
    print(f"{circuit.name}: {r.stats['steps']} steps to {r.stop * 1e6:.1f} us, saved {out}")
    for name, b in getattr(pr, "boards", {}).items():
        print(f"  board {name} ({b['kind']}): {len(b['blocks'])} blocks, ports {', '.join(b['ports'])}")
    for s in pr.config.get("supply", []):
        print(f"  {s['name']} ({s['net']}): average {r.supply_current(s['name']) * 1e3:.2f} mA")
    if pr.layout is not None:
        print(f"layout: {len(pr.layout.models)} net(s) with routed traces, "
              f"{len(pr.layout.skipped)} left as single nodes")
        print(pr.layout.table())
    from quirket.rf.outside import messages

    for w in messages(circuit):  # S-parameter data the run held past its range
        print(f"warning: {w}")
    rows = [x[1] if isinstance(x, tuple) else x for x in pr.rows]
    unmapped = [x.ref for x in rows if not x.blocks and not x.flag]
    return 1 if unmapped else 0


def cmd_view(a) -> int:
    from quirket.viewer import serve
    from quirket.viewer.session import open_result, resolve

    data, path = None, a.result or ""
    if a.result:
        kind, target = resolve(a.result)
        if kind == "project":
            from quirket.project import load as load_project

            pr = load_project(target)
            out = pr.root / "runs" / f"{pr.root.name}.qres"
            out.parent.mkdir(parents=True, exist_ok=True)
            print(f"running {pr.root.name} ...")
            pr.run(save_to=out)
            data = open_result(out, a.pcb or pr.file("pcb"), title=pr.root.name)
        else:
            data = open_result(target, a.pcb)
    if a.html:
        if data is None:
            raise ValueError("--html needs a result or project to write")
        from quirket.viewer.export import export_html

        print(f"wrote {export_html(data, a.html)}")
        return 0
    serve(data, port=a.port, open_browser=not a.no_browser, path=path)
    return 0


def cmd_app(a) -> int:
    from quirket.app.api import AppState
    from quirket.viewer import serve

    serve(None, port=a.port, open_browser=not a.no_browser, app=AppState(a.path), page="lab.html")
    return 0


def _test_line(i: dict) -> str:
    if i["kind"] == "number":
        v = i["value"]
        return f"  {i['name']}: {v:.6g} {i['unit']}".rstrip() if isinstance(v, float) else f"  {i['name']}: {v} {i['unit']}".rstrip()
    if i["kind"] == "check":
        return f"  [{'pass' if i['ok'] else 'FAIL'}] {i['name']}" + (f": {i['detail']}" if i["detail"] else "")
    if i["kind"] == "table":
        return f"  table {i['name']}: {len(i.get('rows', []))} rows"
    if i["kind"] == "curve":
        return f"  curve {i['name']}: {', '.join(i.get('series', {}))}"
    return f"  {i.get('text', i.get('name', ''))}"


def _test_job(job: dict) -> dict:
    """One test run (a worker of :func:`cmd_test`): the run's folder, its results or error."""
    import time

    from quirket import testing

    out, man = Path(job["out"]), job["man"]
    t0 = time.time()
    try:
        res = testing.run(job["setup"], out, job["key"], job["params"])
    except Exception as e:  # noqa: BLE001  (reported with the other runs)
        err = f"{type(e).__name__}: {e}"
        if man:
            from quirket.app.store import write_json

            write_json(out / "manifest.json", {**man, "status": "failed", "error": err,
                                               "seconds": round(time.time() - t0, 2)})
        return {**job, "error": err}
    if man:
        from quirket.app.store import write_json

        write_json(out / "manifest.json", {**man, **res, "status": "done",
                                           "seconds": round(time.time() - t0, 2)})
    return {**job, "res": res}


def _sweep(specs: list[str]) -> list[dict]:
    """``NAME=V1,V2`` settings to every combination of their values."""
    import itertools

    names, values = [], []
    for kv in specs:
        k, _, v = kv.partition("=")
        if not k or not v:
            raise ValueError(f"--sweep {kv!r}: expected NAME=V1,V2,...")
        names.append(k)
        values.append(v.split(","))
    return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*values)]


def cmd_test(a) -> int:
    """Run a project's tests from the command line (CI, scripts): the same runs the app makes.
    Several tests, or a test over a sweep of its settings, run as independent jobs on up to
    ``--jobs`` cores (1 unless asked: see :mod:`quirket.parallel`)."""
    from quirket import parallel, testing
    from quirket.project import load

    pr = load(a.setup)
    found = testing.find(pr.root)
    if not a.test:
        for key, d in found.items():
            print(f"{key}" + (f"  ({d['error']})" if d.get("error") else f"  {d.get('doc') or ''}".rstrip()))
        return 0
    base = dict(kv.split("=", 1) for kv in a.set)
    if a.bench is not None:
        base["bench"] = a.bench
    combos = _sweep(a.sweep) or [{}]
    jobs = []
    for name in a.test:
        key = name if name in found else next((k for k in found if k.endswith(":" + name)), name)
        spec = found.get(key)
        if spec is None or spec.get("error"):
            raise ValueError((spec or {}).get("error") or f"this project has no test {key!r}")
        for combo in combos:
            params = {**base, **combo}
            if a.out:
                sub = Path(a.out)
                if len(a.test) > 1:
                    sub = sub / key.rpartition(":")[2]
                if combo:
                    sub = sub / "_".join(f"{k}={v}" for k, v in combo.items())
                sub.mkdir(parents=True, exist_ok=True)
                # the same manifest as a library run, so the tables and curves are kept
                out, man = sub, {"id": sub.name, "test": key, "title": spec["title"],
                                 "params": params, "project": str(pr.path), "status": "running"}
            else:  # into the project's run library, so the app lists it beside its own runs
                from quirket.app.runs import new_run

                out, man = new_run(pr.path, key, spec["title"], params)
            jobs.append({"setup": str(pr.path), "key": key, "params": params, "combo": combo,
                         "out": str(out), "man": man})

    status = 0

    def report(_k, r):
        nonlocal status
        label = r["key"] + "".join(f" {k}={v}" for k, v in r["combo"].items())
        if "error" in r:
            print(f"{label}: failed: {r['error']}")
            status = max(status, 2)
            return
        summ = r["res"]["summary"]
        print(f"{label}" + (f" (bench {summ['bench']})" if summ.get("bench") else "")
              + f": files in {r['out']}")
        for i in summ["results"]:
            print(_test_line(i))
        for w in [*summ.get("copper_warnings", []), *summ.get("data_warnings", [])]:
            print(f"  warning: {w}")
        if "pass" in summ:
            print("PASS" if summ["pass"] else "FAIL")
            if not summ["pass"]:
                status = max(status, 1)

    n = parallel.resolve_jobs(a.jobs)
    if len(jobs) > 1:
        print(f"{len(jobs)} runs on {min(n, len(jobs))} of {os.cpu_count()} cores")
    done = parallel.run_all(_test_job, jobs, jobs=n, on_done=None if len(jobs) == 1 else report)
    if len(jobs) == 1:  # one run: its error is the command's
        if "error" in done[0]:
            raise RuntimeError(done[0]["error"])
        report(0, done[0])
    return status


def cmd_trust(a) -> int:
    from quirket import trust

    if not a.folder:
        for f in trust.folders():
            print(f)
        return 0
    print(f"trusted {trust.add(a.folder)}")
    return 0


def cmd_mcp(a) -> int:
    from quirket.mcp_server import main as serve

    return serve()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="quirket", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("import", help="map a KiCad project and print the mapping report")
    p.add_argument("board")
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("check", help="cross-check schematic and .kicad_pcb")
    p.add_argument("board")
    p.add_argument("--pcb")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("run", help="run a quirket.toml and save the result")
    p.add_argument("setup")
    p.add_argument("-o", "--out")
    p.add_argument("--layout", metavar="NETS", nargs="?", const="all",
                   help="insert routed traces from the .kicad_pcb for these nets (comma list or "
                        "patterns; bare --layout = all signal nets; --layout= turns it off)")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("view", help="open the viewer on a result or project (or empty)")
    p.add_argument("result", nargs="?", default="",
                   help=".qres file, or a project folder / quirket.toml (run first)")
    p.add_argument("--pcb", help=".kicad_pcb to link (default: the one the run recorded)")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--html", metavar="OUT",
                   help="write a self-contained HTML viewer to OUT instead of serving")
    p.set_defaults(fn=cmd_view)
    p = sub.add_parser("app", help="open the app on a workspace or project folder (or empty)")
    p.add_argument("path", nargs="?", default="", help="workspace or project folder")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_app)
    p = sub.add_parser("test", help="run one of a project's own tests and print its results")
    p.add_argument("setup", help="project folder or quirket.toml")
    p.add_argument("test", nargs="*", default=[],
                   help="tests/file.py:function or a function name (several run as separate jobs); none lists them")
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="a setting of the test (supply.NAME=V: a [[supply]]'s volts)")
    p.add_argument("--sweep", action="append", default=[], metavar="NAME=V1,V2",
                   help="run the test once per value (several --sweep: every combination)")
    p.add_argument("--jobs", default=None, metavar="N",
                   help="cores for independent runs: a number, or 'auto' (all but two); "
                        "default QUIRKET_JOBS, else 1")
    p.add_argument("--bench", help="the bench to run under (default: the project's)")
    p.add_argument("-o", "--out", help="folder for the run's files (default: a new run in the project's runs/)")
    p.set_defaults(fn=cmd_test)
    p = sub.add_parser("trust", help="let the app and the MCP server run a folder's own Python")
    p.add_argument("folder", nargs="?", default="", help="a project or workspace folder; none lists them")
    p.set_defaults(fn=cmd_trust)
    p = sub.add_parser("mcp", help="serve Quirket to an agent over MCP (standard input and output)")
    p.set_defaults(fn=cmd_mcp)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"quirket {a.cmd}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
