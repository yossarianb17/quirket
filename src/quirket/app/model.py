"""What the app shows about a project (M7): boards, parts and how each was filled, where each
part sits (PCB and schematic), nets, ports, links and the code of every block class.

``project_model(path)`` reads a single-board project or a system (``[[board]]`` tables) and
returns plain JSON-able data. Nothing is simulated; the circuit is only built.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import numpy as np

from quirket.core.block import Analog, Digital, Param

KINDS = {"part library": "library", "passive": "passive", "pull (digital)": "passive",
         "KiCad Sim fields": "passive", "fixture": "fixture", "connector": "port",
         "project block": "project", "excluded in KiCad": "skipped", "mechanical": "skipped",
         "crystal": "skipped", "Quirket field": "library", "skipped in the project": "skipped",
         "S-parameters": "project"}


def part_kind(row) -> str:
    """library / passive / project / fixture / port / skipped / needs: how a part was filled."""
    if row.rule in KINDS and (row.blocks or row.rule in ("connector", "fixture", "excluded in KiCad",
                                                          "mechanical", "crystal", "skipped in the project")):
        return KINDS[row.rule]
    return "needs"


def _cls_name(blk) -> str:
    return type(blk).__name__


def class_info(cls, root: Path | None = None) -> dict:
    try:
        f = inspect.getsourcefile(cls)
        src = inspect.getsource(cls)
    except (TypeError, OSError):
        f, src = None, "# source not available"
    rel = ""
    if f:
        p = Path(f)
        for base in (root, Path(__file__).resolve().parents[2]):
            if base is not None:
                try:
                    rel = str(p.resolve().relative_to(Path(base).resolve()))
                    break
                except ValueError:
                    continue
        rel = rel or p.name
    pins = []
    for k, v in cls.pins().items():
        pins.append({"name": k, "domain": getattr(v, "domain", ""), "number": getattr(v, "number", "") or "",
                     "dir": "in" if isinstance(v, Digital) and not getattr(v, "out", False)
                     else "out" if isinstance(v, Digital) else "analog" if isinstance(v, Analog) else "rf"})
    params = [{"name": k, "value": _jsonable(p.value), "unit": p.unit, "description": p.description}
              for k, p in cls.params().items() if isinstance(p, Param)]
    project_file = bool(f) and root is not None and str(Path(f).resolve()).startswith(str(Path(root).resolve()))
    return {"name": cls.__name__, "file": rel, "path": str(f or ""), "source": src,
            "params": params, "pins": pins, "editable": project_file,
            "doc": (inspect.getdoc(cls) or "").split("\n\n")[0]}


def _jsonable(v):
    if isinstance(v, (int, float, str, bool)) or v is None:
        return v
    if isinstance(v, bytes):
        return v.hex()
    return str(v)


def sch_positions(sch: Path) -> dict[str, list[float]]:
    from quirket.io.kicad import parse_sexpr

    try:
        t = parse_sexpr(sch.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for s in t[1:]:
        if not (isinstance(s, list) and s and s[0] == "symbol"):
            continue
        at = next((i for i in s if isinstance(i, list) and i and i[0] == "at"), None)
        ref = next((i[2] for i in s if isinstance(i, list) and len(i) > 2 and i[0] == "property"
                    and i[1] == "Reference"), None)
        if at and ref and not ref.startswith("#"):
            out[ref] = [float(at[1]), float(at[2])]
    return out


def pcb_positions(pcb: Path) -> dict[str, list[float]]:
    """Part reference -> [x, y, width, height] of its pads (mm, board coordinates)."""
    from quirket.io.kicad_pcb import read_pcb

    try:
        board = read_pcb(pcb)
    except (OSError, ValueError):
        return {}
    out = {}
    for ref, fp in board.footprints.items():
        if fp.pads:
            xs, ys = [q.x for q in fp.pads], [q.y for q in fp.pads]
            out[ref] = [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)]
        else:
            out[ref] = [fp.x, fp.y, 0.0, 0.0]
    return out


def _find_sch(pr) -> Path | None:
    for key in ("kicad",):
        f = pr.file(key)
        if f is not None and f.with_suffix(".kicad_sch").exists():
            return f.with_suffix(".kicad_sch")
    pcb = pr.file("pcb")
    if pcb is not None and pcb.with_suffix(".kicad_sch").exists():
        return pcb.with_suffix(".kicad_sch")
    return None


def _board_from_project(name, pr, circuit, classes, prefix=""):
    from quirket.io.kicad import net_name

    nl = pr.netlist
    pcb = pr.file("pcb")
    sch = _find_sch(pr)
    pos_pcb = pcb_positions(pcb) if pcb else {}
    pos_sch = sch_positions(sch) if sch else {}
    parts = []
    for row in pr.rows:
        comp = nl.components[row.ref]
        subs = []
        for b in row.blocks:
            blk = circuit.blocks.get(prefix + b)
            if blk is None:
                continue
            classes.setdefault(_cls_name(blk), type(blk))
            subs.append({"name": b, "cls": _cls_name(blk), "nets": _strip(blk._nets, prefix),
                         "params": {k: _jsonable(v) for k, v in blk._params.items()}})
        parts.append({"ref": row.ref, "value": comp.value, "footprint": comp.footprint.split(":")[-1],
                      "mpn": comp.fields.get("MPN", ""), "datasheet": comp.fields.get("Datasheet", ""),
                      "pins": {k: net_name(v) or "" for k, v in comp.pins.items()},
                      "rule": row.rule, "flag": row.flag, "kind": part_kind(row), "blocks": subs,
                      "pcb": pos_pcb.get(row.ref), "sch": pos_sch.get(row.ref)})
    attached = []  # blocks added by fixtures (the Mega, far ends): not parts of the schematic
    in_parts = {s["name"] for p in parts for s in p["blocks"]}
    for bname, blk in circuit.blocks.items():
        if not bname.startswith(prefix):
            continue
        local = bname[len(prefix):]
        if local in in_parts:
            continue
        classes.setdefault(_cls_name(blk), type(blk))
        attached.append({"name": local, "cls": _cls_name(blk), "nets": _strip(blk._nets, prefix),
                         "params": {k: _jsonable(v) for k, v in blk._params.items()}})
    fixtures = [dict(f) for f in pr.config.get("fixture", [])]
    return {"name": name, "kind": "project", "source": str(pr.path), "pcb": str(pcb or ""),
            "sch": str(sch or ""), "parts": parts, "attached": attached, "fixtures": fixtures,
            "supplies": pr.config.get("supply", []), "overrides": pr.config.get("params", {}),
            "models": dict(pr.config.get("blocks", {})),
            "stimulus": pr.config.get("stimulus", {}), "stop_auto": pr.stop_auto}


def touchstone_summary(net, n: int = 48) -> dict:
    """Frequency range and a coarse |S21| (or |S11| for one port) in dB, for the board box."""
    f = np.asarray(net.f, dtype=float)
    k = np.unique(np.linspace(0, f.size - 1, min(n, f.size)).round().astype(int))
    s = net.s[k, 1, 0] if net.n_ports > 1 else net.s[k, 0, 0]
    db = 20 * np.log10(np.maximum(np.abs(s), 1e-10))
    return {"fmin": float(f[0]), "fmax": float(f[-1]), "points": int(f.size), "ports": int(net.n_ports),
            "trace": "S21" if net.n_ports > 1 else "S11",
            "f": [float(x) for x in f[k]], "db": [round(float(x), 3) for x in db]}


def _strip(nets, prefix):
    return {k: (v[len(prefix):] if prefix and v.startswith(prefix) else v) for k, v in nets.items()}


def project_model(path) -> dict:
    from quirket import project as qp
    from quirket.system import System

    pr = qp.load(path)
    classes: dict[str, type] = {}
    root = pr.root
    if isinstance(pr, System):
        c = pr.build()
        boards = []
        for name, info in pr.boards.items():
            prefix = f"{name}/"
            if info["kind"] in ("project", "kicad"):
                spec = next(s for s in pr.config["board"] if s["name"] == name)
                sub = pr.board_project(spec)
                if sub is not None:
                    sub.build()
                    b = _board_from_project(name, sub, c, classes, prefix)
                    b["kind"] = info["kind"]
                else:
                    b = {"name": name, "kind": "kicad", "parts": [], "attached": []}
            else:
                blocks = []
                for bname in info["blocks"]:
                    blk = c.blocks[bname]
                    classes.setdefault(_cls_name(blk), type(blk))
                    blocks.append({"name": bname[len(prefix):], "cls": _cls_name(blk),
                                   "nets": _strip(blk._nets, prefix),
                                   "params": {k: _jsonable(v) for k, v in blk._params.items()}})
                b = {"name": name, "kind": info["kind"], "source": info["source"], "parts": [],
                     "attached": blocks, "params": info.get("params", {})}
                if info["kind"] == "touchstone":
                    b["touchstone"] = touchstone_summary(c.blocks[info["blocks"][0]].network)
            b["ports"] = {p: _strip(pins, prefix) for p, pins in info["ports"].items()}
            boards.append(b)
        links = c.hierarchy["links"]
        for ln in links:
            for bn in ln["blocks"]:
                classes.setdefault(_cls_name(c.blocks[bn]), type(c.blocks[bn]))
        kind = "system"
    else:
        c = pr.build()
        b = _board_from_project(pr.config.get("board", {}).get("name", root.name), pr, c, classes)
        b["ports"] = {p["ref"]: p["pins"] for p in b["parts"] if p["kind"] == "port"}
        boards, links, kind = [b], [], "project"
    return {"kind": kind, "name": getattr(pr, "name", root.name), "path": str(pr.path),
            "root": str(root), "boards": boards, "links": links, "run": dict(pr.config.get("run", {})),
            "classes": {k: class_info(v, root) for k, v in classes.items()}}
