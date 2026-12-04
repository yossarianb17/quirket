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
         "S-parameters": "project", "covered by another model": "covered",
         "0 ohm link": "passive"}


def part_kind(row) -> str:
    """library / passive / project / fixture / port / covered / skipped / needs: how a part was
    filled."""
    if row.rule in KINDS and (row.blocks or row.rule in ("connector", "fixture", "excluded in KiCad",
                                                          "mechanical", "crystal", "skipped in the project",
                                                          "covered by another model", "0 ohm link")):
        return KINDS[row.rule]
    return "needs"


# What a component is, the same way for every board (KiCad or Python): from the class of the
# block that models it when that says (an SPnT is a switch whatever its designator), else from its
# reference designator. A component neither gives is "unknown" and needs a block.
TYPES = [  # (id, label, class pattern, designator pattern)
    ("switch", "Switches", r"SP\d*T|Switch|Relay|Mux", r"SW|K"),
    ("amplifier", "Amplifiers", r"Amp|LNA|Mixer|Limiter", None),
    ("filter", "Filters and S-parameter blocks", r"SParam|Touchstone|Filter|Network", r"FL"),
    ("line", "Line sections", r"Line|Trace|Section|Stripline|Microstrip|Coax|Cable", r"TL|W"),
    ("source", "Sources", r"Source|Generator|Clock|Stim", r"V|BT"),
    ("load", "Loads and ends", r"Load|Term|Sink", None),
    ("converter", "Data converters (ADC, DAC)", r"ADC|DAC|Converter", None),
    ("ic", "ICs and logic", r"Schmitt|Inverter|Gate|Buffer|Logic|Sequencer|Latch|Flop|Counter|MCU|Mega|Uart|Transceiver|Driver|Receiver|Regulator|LDO|OpAmp",
     r"U|IC"),
    ("connector", "Connectors", r"Connector|Header|Port", r"J|P|CN"),
    ("resistor", "Resistors", r"^Resistor$|Pull", r"R|RN"),
    ("capacitor", "Capacitors", r"^Capacitor$", r"C"),
    ("inductor", "Inductors and ferrites", r"^Inductor$|Ferrite", r"L|FB"),
    ("diode", "Diodes and LEDs", r"Diode|LED|TVS", r"D|LED|CR"),
    ("transistor", "Transistors", r"MOSFET|BJT|Transistor", r"Q"),
    ("crystal", "Crystals and oscillators", r"Crystal|Oscillator", r"Y|X"),
    ("module", "Modules and assemblies", r"Module|Board|Assembly", r"A|M|MOD"),
    ("mechanical", "Mechanical", None, r"H|MH|MK|FID|TP"),
]
PART_NUMBER = r"^[A-Z]{2,}[A-Za-z]*\d{2,}"  # a class named after a part number (AM26C31, QPC6044): an IC
TYPE_LABELS = {t[0]: t[1] for t in TYPES} | {"other": "Other blocks", "unknown": "Not defined"}


def component_type(ref: str, classes=(), categories=()) -> str:
    """What a component is: a block class's own ``category``, else see TYPES (class name, then
    designator). ``classes``: the class names of its blocks; ``categories``: their ``category``."""
    import re

    for cat in categories:
        if cat in TYPE_LABELS:
            return cat
    for cls in classes:
        for tid, _, pat, _ in TYPES:
            if pat and re.search(pat, cls, re.IGNORECASE):
                return tid
    if any(re.match(PART_NUMBER, c) for c in classes):
        return "ic"
    prefix = re.match(r"^([A-Za-z]+)\d", ref or "")
    if prefix:
        for tid, _, _, pat in TYPES:
            if pat and re.fullmatch(f"(?:{pat})", prefix.group(1)):
                return tid
    return "other" if classes else "unknown"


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
                    rel = p.resolve().relative_to(Path(base).resolve()).as_posix()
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


def unfilled_zones(pcb: Path | None) -> list[dict]:
    """Zones the PCB file has outlines for but no fill (copper missing until KiCad fills them
    and the file is saved): what the board view warns about on import."""
    from quirket.io.kicad_pcb import read_pcb

    if not pcb:
        return []
    try:
        board = read_pcb(pcb)
    except (OSError, ValueError):
        return []
    return [{"net": z.net, "layers": list(z.layers), "name": z.name} for z in board.unfilled]


def pcb_positions(pcb: Path) -> dict[str, list[float]]:
    """Part reference -> [x, y, width, height, side, angle]: the box round the part's body
    (its courtyard, else its fab outline, else its pads' copper; mm, board coordinates,
    rotation included), side 0 for a top-side footprint and 1 for bottom, and the footprint's
    rotation (degrees)."""
    import math

    from quirket.io.kicad_pcb import read_pcb

    try:
        board = read_pcb(pcb)
    except (OSError, ValueError):
        return {}
    out = {}
    for ref, fp in board.footprints.items():
        if fp.body:
            xs = [v for g in fp.body for v in (g[0], g[2])]
            ys = [v for g in fp.body for v in (g[1], g[3])]
            out[ref] = [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)]
        elif fp.pads:
            lo_x, hi_x, lo_y, hi_y = [], [], [], []
            for q in fp.pads:
                a = math.radians(q.angle)
                hx = abs(q.w * math.cos(a)) / 2 + abs(q.h * math.sin(a)) / 2
                hy = abs(q.w * math.sin(a)) / 2 + abs(q.h * math.cos(a)) / 2
                cx, cy = q.cx or q.x, q.cy or q.y
                lo_x.append(cx - hx), hi_x.append(cx + hx), lo_y.append(cy - hy), hi_y.append(cy + hy)
            x0, x1, y0, y1 = min(lo_x), max(hi_x), min(lo_y), max(hi_y)
            out[ref] = [(x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0]
        else:
            out[ref] = [fp.x, fp.y, 0.0, 0.0]
        out[ref] += [1 if fp.layer.startswith("B.") else 0, fp.angle]
    return out


def python_board_pcb(spec: dict, root: Path) -> Path | None:
    """The PCB behind a Python board: its ``pcb`` key, else a parameter that names a
    .kicad_pcb file or a folder holding exactly one."""
    cands = [spec["pcb"]] if spec.get("pcb") else []
    cands += [v for v in spec.get("params", {}).values() if isinstance(v, str) and v]
    for v in cands:
        q = Path(v) if Path(v).is_absolute() else root / v
        try:
            if q.is_file() and q.suffix == ".kicad_pcb":
                return q
            if q.is_dir():
                found = sorted(q.glob("*.kicad_pcb"))
                if len(found) == 1:
                    return found[0]
        except OSError:
            continue
    return None


def ref_of(name: str, refs) -> str | None:
    """The footprint a block stands for: its own name (``FL1``), or the name less a unit letter
    or a suffix after ``_``, ``~`` or ``.`` (``U201A``, ``U1_sw``)."""
    import re

    if name in refs:
        return name
    m = re.match(r"^([A-Za-z]+\d+)(?:[A-Za-z]|[_~.].*)$", name)
    return m.group(1) if m and m.group(1) in refs else None


PASSIVE_CLASSES = {"Resistor", "Capacitor", "Inductor"}


def block_component(name: str, blk, prefix: str, kind: str, pos_pcb: dict, classes: dict,
                    ref: str | None = None) -> dict:
    """A component from a block a board's own code adds (a Python board's blocks, a project's
    fixtures): the same record as a schematic part. It takes the PCB position of the footprint
    it is named after, if there is one."""
    cls = _cls_name(blk)
    classes.setdefault(cls, type(blk))
    nets = _strip(blk._nets, prefix)
    if kind == "project" and cls in PASSIVE_CLASSES:
        kind = "passive"
    ref = ref if ref in pos_pcb else ref_of(name, pos_pcb)
    return {"ref": name, "value": cls, "footprint": "", "mpn": "", "datasheet": "",
            "pins": dict(nets), "rule": "board code" if kind != "fixture" else "fixture", "flag": "",
            "kind": kind, "type": component_type(name, [cls], [type(blk).category]), "origin": "code",
            "blocks": [{"name": name, "cls": cls, "nets": nets,
                        "params": {k: _jsonable(v) for k, v in blk._params.items()}}],
            "pcb": pos_pcb.get(ref) if ref else None, "footprint_ref": ref or "", "sch": None}


MECHANICAL_REF = r"^(H|MH|MK|FID|TP)\d"


def pcb_only_parts(pcb: Path, parts: list[dict], pos_pcb: dict) -> list[dict]:
    """The footprints on a Python board's PCB that no block of its code claims: components too,
    so the board view shows every part on the board. Holes, fiducials and test points are
    mechanical (left out); the rest have no model until the board's code adds one."""
    import re

    from quirket.io.kicad_pcb import read_pcb

    claimed = {p.get("footprint_ref") for p in parts}
    out = []
    for ref, f in sorted(read_pcb(pcb).footprints.items()):
        if not ref or ref in claimed or ref.startswith("#"):
            continue
        mech = bool(re.match(MECHANICAL_REF, ref))
        out.append({"ref": ref, "value": f.value, "footprint": f.lib_id, "mpn": "", "datasheet": "",
                    "pins": {}, "rule": "mechanical" if mech else "PCB only", "kind": "skipped" if mech else "needs",
                    "flag": "" if mech else "On the PCB, not in the board's code",
                    "type": component_type(ref), "origin": "pcb", "blocks": [],
                    "pcb": pos_pcb.get(ref), "footprint_ref": ref, "sch": None})
    return out


def pcb_drawing(pcb: Path) -> dict:
    """What the board view draws behind the blocks (mm, board coordinates): outline, copper
    tracks, pads and filled zones, per copper layer, top layer first."""
    from quirket.io.kicad_pcb import read_pcb

    b = read_pcb(pcb)
    r = lambda v: round(float(v), 3)
    seg = lambda t: [r(t.x1), r(t.y1), r(t.x2), r(t.y2)] + ([r(t.mid[0]), r(t.mid[1])] if t.mid else [])
    return {"copper": list(b.copper),
            "outline": [seg(t) for t in b.outline],
            "tracks": [{"l": t.layer, "w": r(t.width), "p": seg(t)} for t in b.tracks],
            "pads": [{"ref": f.ref, "l": [x for x in q.layers if x.endswith(".Cu") or x == "*.Cu"],
                      "x": r(q.cx or q.x), "y": r(q.cy or q.y), "w": r(q.w), "h": r(q.h), "a": r(q.angle),
                      "round": q.shape in ("circle", "oval", "roundrect")}
                     for f in b.footprints.values() for q in f.pads],
            "bodies": [{"ref": f.ref, "bottom": f.layer.startswith("B."), "segs": [[r(v) for v in g] for g in f.body]}
                       for f in b.footprints.values() if f.body],
            "zones": [{"l": z.layer, "polys": [[[r(x), r(y)] for x, y in poly] for poly in z.polygons]}
                      for z in b.zones]}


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
                         "params": {k: _jsonable(v) for k, v in blk._params.items()},
                         "confidence": blk.trust()})
        parts.append({"ref": row.ref, "value": comp.value, "footprint": comp.footprint.split(":")[-1],
                      "mpn": comp.fields.get("MPN", ""), "datasheet": comp.fields.get("Datasheet", ""),
                      "pins": {k: net_name(v) or "" for k, v in comp.pins.items()},
                      "rule": row.rule, "flag": row.flag, "kind": part_kind(row), "blocks": subs,
                      "notes": list(getattr(row, "notes", []) or []),
                      "type": component_type(row.ref, [x["cls"] for x in subs],
                                             [getattr(classes.get(x["cls"]), "category", "") for x in subs]),
                      "origin": "schematic",
                      "pcb": pos_pcb.get(row.ref), "footprint_ref": row.ref if row.ref in pos_pcb else "",
                      "sch": pos_sch.get(row.ref)})
    in_parts = {s["name"] for p in parts for s in p["blocks"]}
    on_part = {f["name"]: f["part"] for f in pr.fixtures if "name" in f and "part" in f}
    for bname, blk in circuit.blocks.items():  # blocks the project's fixtures add (the Mega, far ends)
        local = bname[len(prefix):]
        if type(blk).__name__ == "LogicInput":  # inserted to read a strap; not a part
            continue
        if bname.startswith(prefix) and local not in in_parts and local not in pr.bench_blocks:
            parts.append(block_component(local, blk, prefix, "fixture", pos_pcb, classes, on_part.get(local)))
    fixtures = [dict(f) for f in pr.fixtures]
    return {"name": name, "kind": "project", "source": str(pr.path), "pcb": str(pcb or ""),
            "sch": str(sch or ""), "parts": parts, "fixtures": fixtures,
            "supplies": pr.config.get("supply", []), "overrides": pr.config.get("params", {}),
            "models": dict(pr.config.get("blocks", {})),
            "stimulus": pr.stimulus, "stop_auto": pr.stop_auto,
            "bench": pr.bench.name if pr.bench else None, "unfilled_zones": unfilled_zones(pcb)}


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


GROUND_NETS = {"GND", "0", "AGND", "DGND", "PGND"}


def supply_nets(parts: list) -> list[str]:
    """Nets a supply drives (every pin of a DC voltage or current source): drawn as rails, not wires."""
    out = set()
    for p in parts:
        for blk in p["blocks"]:
            if blk["cls"] in ("VSource", "ISource"):
                out |= {n for n in blk["nets"].values() if n and n not in GROUND_NETS}
    return sorted(out)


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
                    b = {"name": name, "kind": "kicad", "parts": []}
            else:
                spec = next(s for s in pr.config["board"] if s["name"] == name)
                pcb = python_board_pcb(spec, root) if info["kind"] == "python" else None
                pos = pcb_positions(pcb) if pcb else {}
                kind = "project" if info["kind"] == "python" else "library"
                parts = [block_component(bname[len(prefix):], c.blocks[bname], prefix, kind, pos, classes)
                         for bname in info["blocks"]]
                if pcb:
                    parts += pcb_only_parts(pcb, parts, pos)
                b = {"name": name, "kind": info["kind"], "source": info["source"], "parts": parts,
                     "pcb": str(pcb or ""), "params": info.get("params", {}),
                     "unfilled_zones": unfilled_zones(pcb)}
                if info["kind"] == "touchstone":
                    b["touchstone"] = touchstone_summary(c.blocks[info["blocks"][0]].network)
            b["ports"] = {p: _strip(pins, prefix) for p, pins in info["ports"].items()}
            b["rails"] = supply_nets(b["parts"])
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
        b["rails"] = supply_nets(b["parts"])
        boards, links, kind = [b], [], "project"
    return {"kind": kind, "name": getattr(pr, "name", root.name), "path": str(pr.path),
            "root": str(root), "boards": boards, "links": links, "run": dict(pr.config.get("run", {})),
            "classes": {k: class_info(v, root) for k, v in classes.items()},
            "types": [{"id": k, "label": v} for k, v in TYPE_LABELS.items()]}
