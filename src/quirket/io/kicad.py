"""KiCad schematic netlist import (``.net``, KiCad 6/7/8 "export" s-expression format).

``read_netlist(path)`` parses components and nets. ``build_circuit(netlist, rules)`` binds every
component to block classes through mapping rules and returns the circuit plus a mapping report
in which every part is either mapped to blocks or flagged with a reason.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from quirket.core.circuit import Circuit

# ---------------------------------------------------------------------------------------------
# s-expressions


def parse_sexpr(text: str):
    tokens = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack: list[list] = [[]]
    for tok in tokens:
        if tok == "(":
            stack.append([])
        elif tok == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif tok.startswith('"'):
            stack[-1].append(bytes(tok[1:-1], "utf-8").decode("unicode_escape"))
        else:
            stack[-1].append(tok)
    if len(stack) != 1:
        raise ValueError("unbalanced parentheses in netlist")
    return stack[0][0] if len(stack[0]) == 1 else stack[0]


def _find(node, key):
    for item in node[1:] if isinstance(node, list) else []:
        if isinstance(item, list) and item and item[0] == key:
            yield item


def _first(node, key, default=None):
    for item in _find(node, key):
        return item[1] if len(item) > 1 else default
    return default


# ---------------------------------------------------------------------------------------------
@dataclass
class Component:
    ref: str
    value: str
    footprint: str = ""
    lib: str = ""
    part: str = ""
    fields: dict = field(default_factory=dict)
    pins: dict = field(default_factory=dict)  # pin number -> net name


@dataclass
class Netlist:
    source: str
    components: dict[str, Component]
    nets: dict[str, list[tuple[str, str]]]
    comment: str = ""


def find_kicad_cli() -> str | None:
    """Path of ``kicad-cli`` (KiCad 7 or later), from $KICAD_CLI or PATH, else None."""
    import os
    import shutil

    return os.environ.get("KICAD_CLI") or shutil.which("kicad-cli")


def export_netlist(source, out=None) -> Path:
    """Run ``kicad-cli sch export netlist`` on a ``.kicad_sch`` or ``.kicad_pro``."""
    import subprocess
    import tempfile

    src = Path(source)
    sch = src.with_suffix(".kicad_sch") if src.suffix == ".kicad_pro" else src
    if not sch.exists():
        raise FileNotFoundError(f"{sch}: no root schematic next to the project")
    cli = find_kicad_cli()
    if cli is None:
        raise RuntimeError("kicad-cli not found (install KiCad 7+ or set KICAD_CLI); "
                           "or export the netlist from KiCad and pass the .net file")
    out = Path(out) if out else Path(tempfile.mkdtemp(prefix="quirket-")) / (sch.stem + ".net")
    r = subprocess.run([cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o",
                        str(out), str(sch)], capture_output=True, text=True, check=False)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"kicad-cli failed on {sch}:\n{r.stdout}{r.stderr}")
    return out


def read_project(path) -> Netlist:
    """Netlist of a KiCad project: ``.kicad_pro`` / ``.kicad_sch`` (via kicad-cli) or ``.net``."""
    p = Path(path)
    if p.is_dir():
        pros = sorted(p.glob("*.kicad_pro"))
        if len(pros) != 1:
            raise ValueError(f"{p}: expected one .kicad_pro, found {len(pros)}")
        p = pros[0]
    if p.suffix in (".kicad_pro", ".kicad_sch"):
        nl = read_netlist(export_netlist(p))
        nl.source = str(p)
        return nl
    return read_netlist(p)


def read_netlist(path) -> Netlist:
    text = Path(path).read_text()
    tree = parse_sexpr(text)
    if not (isinstance(tree, list) and tree and tree[0] == "export"):
        raise ValueError(f"{path}: not a KiCad export netlist")
    design = next(_find(tree, "design"), [])
    comps: dict[str, Component] = {}
    for sec in _find(tree, "components"):
        for comp in _find(sec, "comp"):
            ref = _first(comp, "ref")
            lib = next(_find(comp, "libsource"), [])
            fields = {}
            for prop in _find(comp, "property"):  # KiCad 7+: every field, incl. DNP flags
                name, val = _first(prop, "name"), _first(prop, "value", "")
                if name and name not in ("Sheetname", "Sheetfile"):
                    fields[name] = val
            for fs in _find(comp, "fields"):
                for f in _find(fs, "field"):
                    name = _first(f, "name")
                    fields[name] = f[-1] if isinstance(f[-1], str) else ""
            comps[ref] = Component(ref, _first(comp, "value", ""), _first(comp, "footprint", ""),
                                   _first(lib, "lib", ""), _first(lib, "part", ""), fields)
    nets: dict[str, list] = {}
    for sec in _find(tree, "nets"):
        for net in _find(sec, "net"):
            name = _first(net, "name")
            nodes = []
            for nd in _find(net, "node"):
                ref, pin = _first(nd, "ref"), _first(nd, "pin")
                nodes.append((ref, pin))
                if ref in comps:
                    comps[ref].pins[pin] = name
            nets[name] = nodes
    return Netlist(str(path), comps, nets, _first(design, "source", ""))


# ---------------------------------------------------------------------------------------------
_MULT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6,
         "G": 1e9, "R": 1.0, "r": 1.0,
         "P": 1e-12, "N": 1e-9, "U": 1e-6}  # upper-case p/n/u as schematics write them (150P)


def parse_value(text: str) -> float:
    """KiCad value text to a float: '120', '1k', '4k7', '100n', '10uF', '0R1', '16MHz', '150P'."""
    t = text.strip().replace(" ", "")
    t = re.sub(r"(?i)(ohm|Ω|F|H|Hz)$", "", t)
    m = re.fullmatch(r"(\d*)([pnuµmkKMGRrPNU])(\d*)", t)
    if m and (m.group(1) or m.group(3)):
        return float(f"{m.group(1) or 0}.{m.group(3) or 0}") * _MULT[m.group(2)]
    m = re.fullmatch(r"([0-9.]+(?:[eE][-+]?\d+)?)([pnuµmkKMGPNU]?)", t)
    if not m:
        raise ValueError(f"cannot read value {text!r}")
    return float(m.group(1)) * (_MULT[m.group(2)] if m.group(2) else 1.0)


def net_name(name: str | None) -> str | None:
    """KiCad net to Quirket net: hierarchical slashes dropped, ground nets become GND."""
    if name is None:
        return None
    n = name.lstrip("/")
    if n.upper() in ("GND", "GNDD", "GNDA", "0", "VSS"):
        return "GND"
    return n


@dataclass
class Rule:
    """``match(component) -> bool``; ``make(component, pins) -> list of blocks`` or a flag text."""

    name: str
    match: object
    make: object


@dataclass
class MapRow:
    ref: str
    value: str
    rule: str
    blocks: list[str]
    flag: str = ""


def build_circuit(nl: Netlist, rules: list[Rule], name: str = "board"):
    """Bind each component through the first matching rule. Returns (circuit, report rows)."""
    c = Circuit(name)
    rows = []
    for ref in sorted(nl.components, key=_natural):
        comp = nl.components[ref]
        pins = {p: net_name(n) for p, n in comp.pins.items()}
        for rule in rules:
            if rule.match(comp):
                try:
                    out = rule.make(comp, pins)
                except (ValueError, KeyError, TypeError) as e:
                    out = f"rule {rule.name!r} failed: {e}"
                if isinstance(out, str):
                    rows.append(MapRow(ref, comp.value, rule.name, [], out))
                else:
                    for blk in out:
                        c.add(blk)
                    rows.append(MapRow(ref, comp.value, rule.name, [b.name for b in out]))
                break
        else:
            rows.append(MapRow(ref, comp.value, "", [], "no rule matches; not simulated"))
    return c, rows


def _natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]


def report_table(rows: list[MapRow]) -> str:
    out = ["| ref | value | rule | blocks | flag |", "|---|---|---|---|---|"]
    for r in rows:
        blocks = ", ".join(r.blocks) if len(r.blocks) <= 4 else f"{len(r.blocks)} blocks"
        out.append(f"| {r.ref} | {r.value} | {r.rule} | {blocks} | {r.flag} |")
    return "\n".join(out)
