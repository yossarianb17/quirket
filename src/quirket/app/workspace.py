"""The app's project: open one, add boards, link them, give parts blocks, save block code (M7).

Every change is written to the project's own plain files (``quirket.toml``, ``blocks/*.py``),
so the app keeps no state of its own and anything else that edits those files (an editor, a
script, Claude) sees the same project. TOML is edited as text, table by table, so comments
and the order of the rest of the file are kept.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

_BARE = re.compile(r"^[A-Za-z0-9_-]+$")
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{toml_key(k)} = {toml_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"cannot write {type(v).__name__} to TOML")


def toml_key(k: str) -> str:
    return k if _BARE.match(k) else json.dumps(k)


def _tables(text: str):
    """(start, end, header) of every table in the text, by line."""
    heads = [(m.start(), m.group(0).strip()) for m in re.finditer(r"(?m)^\s*\[\[?[^\]\n]+\]\]?[ \t]*(#.*)?$", text)]
    out = []
    for i, (s, h) in enumerate(heads):
        e = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        out.append((s, e, h.split("#")[0].strip()))
    return out


class Workspace:
    """One project the app has open: a system (``[[board]]`` tables) or a single board."""

    def __init__(self, path):
        p = Path(path).expanduser()
        if p.is_dir():
            p = p / "quirket.toml"
        self.path = p.resolve()

    @property
    def root(self) -> Path:
        return self.path.parent

    def config(self) -> dict:
        if not self.path.exists():
            return {}
        with open(self.path, "rb") as f:
            return tomllib.load(f)

    def kind(self) -> str:
        cfg = self.config()
        if not cfg:
            return "empty"
        return "system" if isinstance(cfg.get("board"), list) else "project"

    def model(self) -> dict:
        from quirket.app.model import project_model

        k = self.kind()
        if k == "empty":
            return {"kind": "empty", "name": self.root.name, "path": str(self.path),
                    "root": str(self.root), "boards": [], "links": [], "classes": {}}
        try:
            return project_model(self.path)
        except Exception as e:  # noqa: BLE001 - shown in the app; the files stay editable
            cfg = self.config()
            specs = cfg.get("board", []) if k == "system" else [cfg.get("board", {})]
            boards = [{"name": b.get("name", self.root.name), "kind": "error", "parts": [], "attached": [],
                       "ports": {}, "source": next((str(b[x]) for x in ("project", "kicad", "netlist", "block",
                                                                     "touchstone") if x in b), "")}
                      for b in specs]
            return {"kind": k, "name": self.root.name, "path": str(self.path), "root": str(self.root),
                    "boards": boards, "links": [], "classes": {}, "error": f"{type(e).__name__}: {e}"}

    # editing -------------------------------------------------------------------------------
    def _text(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.exists() else ""

    def _write(self, text: str):
        tomllib.loads(text)  # never leave a file that does not parse
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")

    def _rel(self, p: Path) -> str:
        import os

        return Path(os.path.relpath(Path(p).resolve(), self.root)).as_posix()

    def add_board(self, source, name: str | None = None) -> dict:
        """Import a board: a project folder or quirket.toml, a .kicad_pro, a .net, or a
        Touchstone file. Creates the system file if the folder has none."""
        if self.kind() == "project":
            raise ValueError(f"{self.path} describes one board. Open or create a workspace "
                             "folder to combine boards (each board keeps its own folder).")
        src = Path(source).expanduser().resolve()
        if src.is_dir():
            if (src / "quirket.toml").exists():
                src = src / "quirket.toml"
            else:
                pros = sorted(src.glob("*.kicad_pro")) or sorted(src.glob("*/*.kicad_pro"))
                if not pros:
                    raise ValueError(f"{src}: no quirket.toml or .kicad_pro in this folder")
                src = pros[0]
        suf = src.suffix.lower()
        if not src.exists():
            raise ValueError(f"{src} does not exist")
        if suf == ".toml":
            entry = {"project": self._rel(src.parent if src.name == "quirket.toml" else src)}
            with open(src, "rb") as f:
                if isinstance(tomllib.load(f).get("board"), list):
                    raise ValueError(f"{src} is itself a system; import its boards one at a time")  # noqa: TRY004
        elif suf == ".kicad_pro":
            from quirket.io.kicad import find_kicad_cli

            nets = [p for d in (src.parent, src.parent / "build") for p in d.glob(src.stem + ".net")]
            # without kicad-cli the schematic cannot be read; a netlist exported beside it can
            entry = {"netlist": self._rel(nets[0])} if nets and find_kicad_cli() is None else {"kicad": self._rel(src)}
            pcb = src.with_suffix(".kicad_pcb")
            if pcb.exists():
                entry["pcb"] = self._rel(pcb)
        elif suf == ".net":
            entry = {"netlist": self._rel(src)}
        elif re.fullmatch(r"\.s\d+p", suf):
            entry = {"touchstone": self._rel(src)}
        else:
            raise ValueError(f"{src.name}: expected a project folder, quirket.toml, .kicad_pro, .net or .sNp")
        cfg = self.config()
        used = {b["name"] for b in cfg.get("board", [])}
        base = re.sub(r"[^A-Za-z0-9_]", "_", name or (src.parent.name if src.name in ("quirket.toml",) else src.stem))
        base = base if _NAME.match(base) else "b_" + base
        nm, k = base, 2
        while nm in used:
            nm, k = f"{base}_{k}", k + 1
        text = self._text()
        if not text:
            text = f"# Quirket system: boards and the links between them (written by the app).\n\n[system]\nname = {toml_value(self.root.name)}\n"
        block = "\n[[board]]\n" + f"name = {toml_value(nm)}\n" + "".join(f"{toml_key(k)} = {toml_value(v)}\n" for k, v in entry.items())
        self._write(self._insert_before_run(text, block))
        return {"name": nm, **entry}

    @staticmethod
    def _insert_before_run(text, block):
        for s, _e, h in _tables(text):
            if h == "[run]":
                return text[:s].rstrip("\n") + "\n" + block + "\n" + text[s:]
        return text.rstrip("\n") + "\n" + block

    def add_link(self, frm: str, to: str, pins: dict | None = None, via: dict | None = None) -> dict:
        if self.kind() != "system":
            raise ValueError("links join boards of a system; import a board first")
        from quirket.system import System

        entry = {"from": frm, "to": to}
        if pins:
            entry["pins"] = {str(k): str(v) for k, v in pins.items()}
        if via:
            entry["via"] = via
        text = self._text()
        block = "\n[[link]]\n" + "".join(f"{toml_key(k)} = {toml_value(v)}\n" for k, v in entry.items())
        new = self._insert_before_run(text, block)
        System(self.path, tomllib.loads(new)).build()  # refuse a link that does not build
        self._write(new)
        return entry

    def remove_link(self, index: int):
        text = self._text()
        links = [(s, e) for s, e, h in _tables(text) if h == "[[link]]"]
        if not 0 <= index < len(links):
            raise ValueError(f"no link {index}")
        s, e = links[index]
        self._write(text[:s] + text[e:])

    def remove_board(self, name: str):
        cfg = self.config()
        if any(ln["from"].split(".")[0] == name or ln["to"].split(".")[0] == name for ln in cfg.get("link", [])):
            raise ValueError(f"board {name!r} still has links; remove them first")
        text = self._text()
        for s, e, h in _tables(text):
            if h == "[[board]]" and re.search(rf'(?m)^name\s*=\s*"{re.escape(name)}"', text[s:e]):
                self._write(text[:s] + text[e:])
                return
        raise ValueError(f"no board {name!r}")

    # blocks --------------------------------------------------------------------------------
    def block_template(self, board: str, ref: str) -> dict:
        part = self._part(board, ref)
        cls = re.sub(r"[^A-Za-z0-9]", "", (part["value"] or ref).title()) or ref
        cls = cls if cls[:1].isalpha() else "Part" + cls
        rails = {"GND", "+5V", "+3V3", "VCC", "+3.3V", "+12V"}
        lines = []
        for pin, net in sorted(part["pins"].items(), key=lambda x: _natural(x[0])):
            if not net or net.startswith("unconnected"):
                continue
            ident = re.sub(r"\W", "_", pin)
            ident = ident if ident[:1].isalpha() else "P" + ident
            kind = "Analog" if net in rails or net.startswith("+") else "Digital"
            lines.append(f'    {ident} = {kind}(number="{pin}")  # net {net}')
        code = (f'"""{part["value"]} ({ref}) at its pins.\n\nTODO: what this block models; cite the '
                f'datasheet revision for every Param.\n"""\n\nfrom quirket.core.block import Analog, Block, '
                f'Digital, Param\n\n\nclass {cls}(Block):\n    """{part["value"]}."""\n\n' + "\n".join(lines) +
                '\n\n    def build(self, b):\n        """Analog insides from ready-made pieces (b.resistor, '
                'b.driver, ...)."""\n\n    async def process(self):\n        """Digital behaviour, if any."""\n')
        return {"file": f"blocks/{ref.lower()}.py", "cls": cls, "code": code}

    def _part(self, board, ref):
        m = self.model()
        b = next((x for x in m["boards"] if x["name"] == board), None)
        if b is None:
            raise ValueError(f"no board {board!r}")
        p = next((x for x in b["parts"] if x["ref"] == ref), None)
        if p is None:
            raise ValueError(f"board {board!r} has no part {ref!r}")
        return p

    def _safe(self, rel: str) -> Path:
        f = (self.root / rel).resolve()
        if self.root.resolve() not in f.parents or f.suffix != ".py":
            raise ValueError(f"{rel}: block files are .py files inside the project folder")
        return f

    def save_block(self, board: str, ref: str, file: str, cls: str, code: str) -> dict:
        """Write a block file and map part ``ref`` of ``board`` to its class."""
        f = self._safe(file)
        compile(code, str(f), "exec")
        if not re.search(rf"(?m)^class {re.escape(cls)}\b", code):
            raise ValueError(f"{file} defines no class {cls}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(code, encoding="utf-8")
        spec = f"{self._rel(f)}:{cls}"
        text = self._text()
        if self.kind() == "system":
            for s, e, h in _tables(text):
                seg = text[s:e]
                if h == "[[board]]" and re.search(rf'(?m)^name\s*=\s*"{re.escape(board)}"', seg):
                    seg = re.sub(rf'(?m)^blocks\.{re.escape(toml_key(ref))}\s*=.*\n', "", seg)
                    m = re.search(r"(?m)^name\s*=.*\n", seg)
                    seg = seg[:m.end()] + f"blocks.{toml_key(ref)} = {toml_value(spec)}\n" + seg[m.end():]
                    self._write(text[:s] + seg + text[e:])
                    return {"file": self._rel(f), "spec": spec}
            raise ValueError(f"no board {board!r}")
        tabs = [(s, e) for s, e, h in _tables(text) if h == "[blocks]"]
        line = f"{toml_key(ref)} = {toml_value(spec)}\n"
        if tabs:
            s, e = tabs[0]
            seg = re.sub(rf"(?m)^{re.escape(toml_key(ref))}\s*=.*\n", "", text[s:e])
            nl = seg.index("\n") + 1
            text = text[:s] + seg[:nl] + line + seg[nl:] + text[e:]
        else:
            text = text.rstrip("\n") + "\n\n[blocks]  # parts given blocks in the app\n" + line
        self._write(text)
        return {"file": self._rel(f), "spec": spec}

    def save_source(self, file: str, code: str) -> dict:
        """Save edits to a block file that belongs to this project (library files are read-only)."""
        f = self._safe(file)
        compile(code, str(f), "exec")
        if not f.exists():
            raise ValueError(f"{file} does not exist")
        f.write_text(code, encoding="utf-8")
        return {"file": self._rel(f)}


def _natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]
