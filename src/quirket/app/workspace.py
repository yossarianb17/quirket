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
    heads = [(m.start(), m.group(0).strip()) for m in re.finditer(r"(?m)^[ \t]*\[\[?[^\]\n]+\]\]?[ \t]*(#.*)?$", text)]
    out = []
    for i, (s, h) in enumerate(heads):
        e = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        out.append((s, e, h.split("#")[0].strip()))
    return out


def check_bench_tests(bench: str, tests, project_path=None) -> None:
    """Each ``[[bench.NAME.test]]`` is a test the app has, with settings it takes (the bench
    itself is the test's bench)."""
    from quirket.app.runs import all_tests

    have = all_tests(project_path) if tests else {}

    for k, t in enumerate(tests or []):
        where = f"bench {bench!r}, test {k + 1}"
        kind = t.get("type") if isinstance(t, dict) else None
        if kind not in have:
            raise ValueError(f"{where}: type = {kind!r}; tests: {', '.join(have)}")
        known = set(have[kind]["params"]) - {"bench"}
        extra = sorted(set(t) - known - {"type", "name"})
        if extra:
            raise ValueError(f"{where}: {have[kind]['title']} has no setting "
                             f"{', '.join(map(repr, extra))}; its settings: {', '.join(sorted(known))}")


def render_bench(name: str, b: dict) -> str:
    """One test bench as TOML text: its values, then [bench.NAME.drive] (inline drive tables),
    supply settings, part settings, fixtures, stimulus and tests as their own tables."""
    out = [f"[bench.{toml_key(name)}]"]
    for k in ("doc", "settle", "stop"):
        if b.get(k) not in (None, ""):
            out.append(f"{k} = {toml_value(b[k])}")
    if b.get("drive"):
        out += ["", f"[bench.{toml_key(name)}.drive]"]
        out += [f"{toml_key(n)} = {toml_value(v)}" for n, v in b["drive"].items()]
    if b.get("supply"):  # [[supply]] settings for this bench: volts or {volts}/{pwl} each
        out += ["", f"[bench.{toml_key(name)}.supply]"]
        out += [f"{toml_key(n)} = {toml_value(v)}" for n, v in b["supply"].items()]
    for ref, vals in (b.get("params") or {}).items():
        out += ["", f"[bench.{toml_key(name)}.params.{toml_key(ref)}]"]
        out += [f"{toml_key(k)} = {toml_value(v)}" for k, v in vals.items()]
    for key in ("stimulus",):
        for sub, vals in (b.get(key) or {}).items():
            out += ["", f"[bench.{toml_key(name)}.{key}.{toml_key(sub)}]"]
            out += [f"{toml_key(k)} = {toml_value(v)}" for k, v in vals.items()]
    for key in ("fixture", "test"):
        for vals in b.get(key) or []:
            out += ["", f"[[bench.{toml_key(name)}.{key}]]"]
            out += [f"{toml_key(k)} = {toml_value(v)}" for k, v in vals.items()]
    return "\n".join(out) + "\n"


def bench_preview(spec: dict | None = None, text: str | None = None, project_path=None) -> dict:
    """The Test benches page's view of a bench being edited, from its form (``spec``: name and
    the bench's values) or its TOML ``text``: both forms, what each drive looks like up to the
    bench's stop time (``lanes``), and the first problem found (``error``)."""
    from quirket.bench import Bench, lanes

    out: dict = {"error": ""}
    try:
        if text is not None:
            cfg = tomllib.loads(text)
            if set(cfg) != {"bench"} or len(cfg["bench"]) != 1:
                raise ValueError("give exactly one test bench: [bench.NAME] and its own tables")
            (name, b), = cfg["bench"].items()
        else:
            name, b = str(spec.get("name") or "new"), {k: v for k, v in dict(spec.get("bench") or {}).items()
                                                          if v not in (None, "")}
        out["name"], out["bench"] = name, b
        out["text"] = text if text is not None else render_bench(name, b)
        bench = Bench.from_config(name, {k: v for k, v in b.items() if k != "drive"})
        marks = [float(x) for t in b.get("test", []) for x in (t.get("at") if isinstance(t.get("at"), list)
                                                               else str(t.get("at") or "").replace(",", " ").split())]
        bench.drive = dict(b.get("drive", {}))
        last = bench.last_event()
        stop = bench.stop or max(last * 1.25, bench.settle * 1.5, max(marks, default=0.0) * 1.1, 1e-9)
        out.update(stop=stop, settle=bench.settle, marks=marks, lanes=lanes(bench.drive, stop))
        check_bench_tests(name, b.get("test", []), project_path)
        Bench.from_config(name, b)
    except (ValueError, TypeError, tomllib.TOMLDecodeError) as e:
        out["error"] = str(e)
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
            m = project_model(self.path)
            m["benches"] = self.benches()
            return m
        except Exception as e:  # noqa: BLE001 - shown in the app; the files stay editable
            from quirket.trust import TrustError

            ask = {"trust": e.info()} if isinstance(e, TrustError) else {}
            cfg = self.config()
            specs = cfg.get("board", []) if k == "system" else [cfg.get("board", {})]
            boards = [{"name": b.get("name", self.root.name), "kind": "error", "parts": [],
                       "ports": {}, "source": next((str(b[x]) for x in ("project", "kicad", "netlist", "block",
                                                                     "touchstone") if x in b), "")}
                      for b in specs]
            return {"kind": k, "name": self.root.name, "path": str(self.path), "root": str(self.root),
                    "boards": boards, "links": [], "classes": {}, "error": f"{type(e).__name__}: {e}", **ask}

    def benches(self) -> dict:
        """{name: {doc, drives, settle, stop}} of the project's test benches, and the default."""
        from quirket.bench import benches

        cfg = self.config()
        return {"default": cfg.get("run", {}).get("bench", ""),
                "list": {k: {"doc": b.doc, "drive": b.drive, "settle": b.settle, "stop": b.stop,
                             "params": b.params, "fixtures": len(b.fixture),
                             "stimulus": sorted(b.stimulus), "tests": b.tests,
                             "raw": cfg["bench"][k]}
                         for k, b in benches(cfg).items()}}

    def set_bench(self, name: str, values: dict, drive: dict, default: bool | None = None) -> dict:
        """Write test bench ``name`` to quirket.toml: ``values`` (doc, settle, stop) and its
        ``drive`` table, {net: TOML value text, e.g. "3.3" or "{ clock = 1e6, high = 3.3 }"};
        an empty text removes that drive. ``default`` makes it (or stops it being) the bench a
        test uses when it names none. The file is checked by building the bench's drives."""
        from quirket.bench import Bench

        name = name.strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("bench name: letters, digits, '_' and '-' only")
        parsed = {}
        for net, txt in drive.items():
            txt = str(txt).strip()
            if not txt:
                parsed[net] = None
                continue
            try:
                parsed[net] = tomllib.loads(f"x = {txt}")["x"]
            except tomllib.TOMLDecodeError:
                raise ValueError(f"drive {net}: {txt!r} is not a TOML value (volts, or a table "
                                 "like {{ clock = 1e6, high = 3.3 }})") from None
        cur = self.config().get("bench", {}).get(name, {})
        Bench.from_config(name, {**{k: v for k, v in cur.items() if k != "drive"},
                                 **{k: v for k, v in values.items() if v not in (None, "")},
                                 "drive": {**cur.get("drive", {}),
                                           **{k: v for k, v in parsed.items() if v is not None}}})
        keep = {k: values[k] for k in ("doc", "settle", "stop") if k in values}
        for k in ("settle", "stop"):
            if keep.get(k) not in (None, ""):
                keep[k] = float(keep[k])
        text = self._text()
        if re.search(r"(?m)^\s*drive\s*=", "".join(
                text[s0:e0] for s0, e0, h in _tables(text) if h == f"[bench.{name}]")):
            keep["drive"] = None  # an inline drive table moves to [bench.NAME.drive]
            parsed = {**cur.get("drive", {}), **parsed}
        self.set_table(f"[bench.{name}]", keep)
        if any(v is not None for v in parsed.values()) or f"[bench.{name}.drive]" in self._text():
            self.set_table(f"[bench.{name}.drive]", parsed)
        if default is not None:
            cur_default = self.config().get("run", {}).get("bench")
            if default:
                self.set_table("[run]", {"bench": name})
            elif cur_default == name:
                self.set_table("[run]", {"bench": None})
        return {"file": str(self.path), "bench": name}

    # test benches as text (the Test benches page) ---------------------------------------------
    def _bench_spans(self, name: str, text: str) -> list[tuple[int, int]]:
        """Where bench ``name``'s tables are in the text: [bench.NAME], [bench.NAME.*] and
        [[bench.NAME.*]], in file order (they need not be together)."""
        pre = (f"[bench.{name}]", f"[bench.{name}.", f"[[bench.{name}.")
        return [(s0, e0) for s0, e0, h in _tables(text) if h.startswith(pre)]

    def bench_text(self, name: str) -> str:
        """Bench ``name`` exactly as quirket.toml has it (comments kept); "" if it has none."""
        text = self._text()
        return "".join(text[s0:e0] for s0, e0 in self._bench_spans(name, text)).rstrip() + "\n" \
            if self._bench_spans(name, text) else ""

    def save_bench_text(self, text: str, old: str = "", default: bool | None = None) -> dict:
        """Write one test bench given as TOML (``[bench.NAME]`` and its sub-tables) in place of
        bench ``old`` (or of the bench it names, or at the end of the file). The bench is checked
        first: its drives must build and each ``[[bench.NAME.test]]`` must be a test the app has,
        with settings that test takes."""
        from quirket.bench import Bench

        try:
            cfg = tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"TOML: {e}") from None
        if set(cfg) != {"bench"} or len(cfg["bench"]) != 1:
            raise ValueError("give exactly one test bench: [bench.NAME] and its own tables, nothing else")
        (name, b), = cfg["bench"].items()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            raise ValueError("bench name: letters, digits, '_' and '-' only")
        check_bench_tests(name, b.get("test", []), self.path)
        Bench.from_config(name, b)
        if name != old and name in self.config().get("bench", {}):
            raise ValueError(f"there is already a bench {name!r}")
        cur = self._text()
        spans = self._bench_spans(old or name, cur)
        body = text.strip() + "\n"
        if spans:
            at = spans[0][0]
            for s0, e0 in reversed(spans):
                cur = cur[:s0] + cur[e0:]
            cur = cur[:at] + body + ("\n" if cur[at:].strip() else "") + cur[at:]
        else:
            cur = (cur.rstrip() + "\n\n" if cur.strip() else "") + body
        self._write(cur)
        run_default = self.config().get("run", {}).get("bench")
        if default or (old and old != name and run_default == old and default is not False):
            self.set_table("[run]", {"bench": name})
        elif default is False and run_default in (name, old):
            self.set_table("[run]", {"bench": None})
        return {"file": str(self.path), "bench": name}

    def delete_bench(self, name: str) -> dict:
        cur = self._text()
        spans = self._bench_spans(name, cur)
        if not spans:
            raise ValueError(f"no bench {name!r}")
        for s0, e0 in reversed(spans):
            cur = cur[:s0] + cur[e0:]
        self._write(re.sub(r"\n{3,}", "\n\n", cur))
        if self.config().get("run", {}).get("bench") == name:
            self.set_table("[run]", {"bench": None})
        return {"file": str(self.path), "deleted": name}

    # editing -------------------------------------------------------------------------------
    def _text(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.exists() else ""

    def _write(self, text: str):
        tomllib.loads(text)  # never leave a file that does not parse
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")

    def _rel(self, p: Path) -> str:
        from quirket.paths import relative

        return relative(p, self.root)

    def add_board(self, source, name: str | None = None) -> dict:
        """Import a board: a project folder or quirket.toml, a .kicad_pro, a .net, a
        Touchstone file, or a Python board (``file.py:function`` or ``module:function``,
        called as ``function(circuit, **params) -> ports``; nothing is run here). Creates the
        system file if the folder has none."""
        if self.kind() == "project":
            raise ValueError(f"{self.path} describes one board. Open or create a workspace "
                             "folder to combine boards (each board keeps its own folder).")
        py = _python_board(source)
        if py is not None:
            where, fn = py
            if where.endswith(".py"):
                f = Path(where).expanduser()
                f = (f if f.is_absolute() else self.root / f).resolve()
                if not f.is_file():
                    raise ValueError(f"{f} does not exist")
                entry, stem = {"block": f"{self._rel(f)}:{fn}"}, fn
            else:
                entry, stem = {"block": f"{where}:{fn}"}, fn
            return self._add_entry(entry, name or stem)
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
            raise ValueError(f"{src.name}: expected a project folder, quirket.toml, .kicad_pro, .net, "
                             ".sNp, or file.py:function / module:function for a Python board")
        return self._add_entry(entry, name or (src.parent.name if src.name in ("quirket.toml",) else src.stem))

    def _add_entry(self, entry: dict, name: str) -> dict:
        """A ``[[board]]`` table for ``entry``, under ``name`` made unique and valid."""
        cfg = self.config()
        used = {b["name"] for b in cfg.get("board", [])}
        base = re.sub(r"[^A-Za-z0-9_]", "_", name)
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

    # settings ------------------------------------------------------------------------------
    def set_table(self, header: str, values: dict, file: Path | None = None) -> dict:
        """Set keys of a single table (``[run]``) in a quirket.toml, keeping its other keys
        and comments; a value of None removes the key. Creates the table if needed."""
        f = Path(file) if file else self.path
        text = f.read_text(encoding="utf-8") if f.exists() else ""
        tabs = [(s, e) for s, e, h in _tables(text) if h == header]
        if tabs:
            s, e = tabs[0]
            seg = text[s:e]
        else:
            text = text.rstrip("\n") + "\n" if text else ""
            seg = f"\n{header}\n" if text else f"{header}\n"
            s = e = len(text)
        for k, v in values.items():
            pat = re.compile(rf"(?m)^{re.escape(toml_key(k))}\s*=.*\n?")
            line = f"{toml_key(k)} = {toml_value(v)}\n" if v is not None and v != "" else ""
            if pat.search(seg):
                seg = pat.sub(lambda _m, line=line: line, seg, count=1)
            elif line:
                end = len(seg.rstrip(" \t\n"))  # after the table's last line, before blank lines
                seg = seg[:end] + "\n" + line.rstrip("\n") + (seg[end:] or "\n")
        new = text[:s] + seg + text[e:]
        tomllib.loads(new)
        f.write_text(new, encoding="utf-8")
        return {"file": str(f)}

    def _set_board_key(self, board: str, key: str, value) -> str:
        """The system text with ``key = value`` set (None or empty: removed) in ``board``'s table."""
        text = self._text()
        for s, e, h in _tables(text):
            seg = text[s:e]
            if h == "[[board]]" and re.search(rf'(?m)^name\s*=\s*"{re.escape(board)}"', seg):
                seg = re.sub(rf"(?m)^{re.escape(key)}\s*=.*\n", "", seg)
                if value:
                    m = re.search(r"(?m)^name\s*=.*\n", seg)
                    seg = seg[:m.end()] + f"{key} = {toml_value(value)}\n" + seg[m.end():]
                return text[:s] + seg + text[e:]
        raise ValueError(f"no board {board!r}")

    def _check_system(self, new: str):
        from quirket.system import System

        try:
            System(self.path, tomllib.loads(new)).build()
        except Exception as e:  # noqa: BLE001 - any build error is shown in the app
            raise ValueError(f"not saved, the system would not build: {type(e).__name__}: {e}") from None

    def set_board_params(self, board: str, params: dict) -> dict:
        """``params = {...}`` of a Python board in the system file."""
        new = self._set_board_key(board, "params", params)
        self._check_system(new)  # refuse params the board rejects
        self._write(new)
        return {"board": board, "params": params}

    def _board_spec(self, board: str | None) -> dict:
        if self.kind() != "system":
            return {}
        spec = next((b for b in self.config().get("board", []) if b.get("name") == board), None)
        if spec is None:
            raise ValueError(f"no board {board!r}")
        return spec

    def set_part_params(self, board: str | None, ref: str, values: dict) -> dict:
        """Parameter overrides of one part (``[params.REF]``), in the file that describes the
        board; values of None or "" go back to the block's default. A name the part's blocks do
        not have is refused (the library would otherwise ignore it without a word)."""
        spec = self._board_spec(board)
        keys = [k for k, v in values.items() if v is not None and v != ""]
        if spec and "project" not in spec:
            if not any(k in spec for k in ("kicad", "netlist")):
                raise ValueError(f"board {board!r} has no parts with parameters")
            allp = dict(spec.get("params", {}))
            cur = {**allp.get(ref, {}), **values}
            cur = {k: v for k, v in cur.items() if v is not None and v != ""}
            if cur:
                allp[ref] = cur
            else:
                allp.pop(ref, None)
            new = self._set_board_key(board, "params", allp)
            from quirket.system import System

            sysm = System(self.path, tomllib.loads(new))
            try:
                c = sysm.build()
            except Exception as e:  # noqa: BLE001 - any build error is shown in the app
                raise ValueError(f"not saved, the system would not build: {type(e).__name__}: {e}") from None
            row = next((r for b, r in sysm.rows if b == board and r.ref == ref), None)
            _check_keys(ref, keys, [c.blocks[f"{board}/{x}"] for x in (row.blocks if row else [])])
            self._write(new)
            return {"file": str(self.path), "params": cur}
        f = self.board_toml(board)
        old = f.read_text(encoding="utf-8")
        self.set_table(f"[params.{toml_key(ref)}]", values, f)
        try:
            from quirket import project as qp

            if self.kind() == "system":
                from quirket.system import System

                sysm = System(self.path, self.config())
                c, rows = sysm.build(), [r for b, r in sysm.rows if b == board]
                pre = f"{board}/"
            else:
                pr = qp.load(f)
                c, rows, pre = pr.build(), pr.rows, ""
            row = next((r for r in rows if r.ref == ref), None)
            _check_keys(ref, keys, [c.blocks[pre + x] for x in (row.blocks if row else [])])
        except Exception as e:  # noqa: BLE001 - any build error is shown in the app
            f.write_text(old, encoding="utf-8")
            raise ValueError(f"not saved: {e}") from None
        return {"file": str(f)}

    def board_toml(self, board: str | None) -> Path:
        """The quirket.toml that describes ``board``: the board's own project file for a
        project board in a system, else the open file."""
        if not board or self.kind() != "system":
            return self.path
        spec = next((b for b in self.config().get("board", []) if b.get("name") == board), None)
        if spec is None:
            raise ValueError(f"no board {board!r}")
        if "project" in spec:
            p = (self.root / spec["project"]).resolve()
            return p / "quirket.toml" if p.is_dir() else p
        return self.path

    def set_supplies(self, board: str | None, supplies: list) -> dict:
        """Replace the ``[[supply]]`` tables of a board's quirket.toml (name, net, volts)."""
        spec = self._board_spec(board)
        if spec and "project" not in spec:
            if not any(k in spec for k in ("kicad", "netlist")):
                raise ValueError(f"board {board!r} takes no supplies")
            rows = [{"name": str(sp.get("name", "")).strip(), "net": str(sp.get("net", "")).strip(),
                     "volts": _volts(sp)} for sp in supplies]
            if any(not r["name"] or not r["net"] for r in rows):
                raise ValueError("each supply needs a name and a net")
            new = self._set_board_key(board, "supply", rows)
            self._check_system(new)
            self._write(new)
            return {"file": str(self.path), "supplies": len(rows)}
        f = self.board_toml(board)
        text = f.read_text(encoding="utf-8")
        tabs = [(s, e) for s, e, h in _tables(text) if h == "[[supply]]"]
        rows = []
        for sp in supplies:
            name, net = str(sp.get("name", "")).strip(), str(sp.get("net", "")).strip()
            if not _NAME.match(name.replace("-", "_")) or not net:
                raise ValueError(f"supply {name or '?'}: give a name and a net")
            rows.append(f"[[supply]]\nname = {toml_value(name)}\nnet = {toml_value(net)}\n"
                        f"volts = {toml_value(_volts(sp))}\n")
        block = "\n".join(rows)
        if tabs:
            first = tabs[0][0]
            for s, e in reversed(tabs):
                text = text[:s] + text[e:]
            head = text[:first].rstrip("\n")
            text = (head + "\n\n" if head else "") + block + ("\n" if block else "") + text[first:].lstrip("\n")
        elif block:
            text = text.rstrip("\n") + "\n\n" + block
        tomllib.loads(text)
        f.write_text(text, encoding="utf-8")
        return {"file": str(f), "supplies": len(rows)}

    def toml_files(self) -> list[str]:
        """quirket.toml files the app may show and edit: the open one, and each project board's."""
        out = [str(self.path)]
        if self.kind() == "system":
            for b in self.config().get("board", []):
                if "project" in b:
                    out.append(str(self.board_toml(b["name"])))
        return out

    def save_toml(self, file: str, text: str) -> dict:
        f = Path(file).resolve()
        if str(f) not in self.toml_files():
            raise ValueError(f"{file}: not a quirket.toml of this workspace")
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"TOML: {e}") from None
        f.write_text(text, encoding="utf-8")
        return {"file": str(f)}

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

    def touchstone_info(self, rel: str) -> dict:
        """What the S-parameter panel shows about a Touchstone file in the project: ports,
        frequency range, the header comments and the pin-out they state."""
        from quirket.rf import touchstone

        f = (self.root / rel).resolve()
        if self.root.resolve() not in f.parents or not re.fullmatch(r"\.s\d+p", f.suffix.lower()):
            raise ValueError(f"{rel}: not a Touchstone file (.sNp) inside the project folder")
        net = touchstone.read(f)
        return {"file": self._rel(f), "ports": int(net.n_ports), "fmin": float(net.f[0]),
                "fmax": float(net.f[-1]), "points": int(net.f.size),
                "header": [c for c in (net.comments or "").splitlines() if c.strip()][:24],
                "pinout": touchstone.pinout(net.comments)}

    def save_block(self, board: str, ref: str, file: str, cls: str, code: str) -> dict:
        """Write a block file and map part ``ref`` of ``board`` to its class."""
        f = self._safe(file)
        compile(code, str(f), "exec")
        if not re.search(rf"(?m)^class {re.escape(cls)}\b", code):
            raise ValueError(f"{file} defines no class {cls}")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(code, encoding="utf-8")
        spec = f"{self._rel(f)}:{cls}"
        self.map_part(board, ref, spec)
        return {"file": self._rel(f), "spec": spec}

    def _blocks_text(self, board: str | None, ref: str, entry) -> str:
        """The open file's text with ``ref``'s ``[blocks]`` entry set (None: removed)."""
        text = self._text()
        if self.kind() == "system":
            for s, e, h in _tables(text):
                seg = text[s:e]
                if h == "[[board]]" and re.search(rf'(?m)^name\s*=\s*"{re.escape(board or "")}"', seg):
                    seg = re.sub(rf'(?m)^blocks\.{re.escape(toml_key(ref))}\s*=.*\n', "", seg)
                    if entry is not None:
                        m = re.search(r"(?m)^name\s*=.*\n", seg)
                        seg = seg[:m.end()] + f"blocks.{toml_key(ref)} = {toml_value(entry)}\n" + seg[m.end():]
                    return text[:s] + seg + text[e:]
            raise ValueError(f"no board {board!r}")
        tabs = [(s, e) for s, e, h in _tables(text) if h == "[blocks]"]
        line = f"{toml_key(ref)} = {toml_value(entry)}\n" if entry is not None else ""
        if tabs:
            s, e = tabs[0]
            seg = re.sub(rf"(?m)^{re.escape(toml_key(ref))}\s*=.*\n", "", text[s:e])
            nl = seg.index("\n") + 1
            return text[:s] + seg[:nl] + line + seg[nl:] + text[e:]
        if not line:
            return text
        return text.rstrip("\n") + "\n\n[blocks]  # parts given models in the app\n" + line

    def map_part(self, board: str | None, ref: str, entry) -> dict:
        """Give part ``ref`` a model in ``[blocks]``: a block (``"file.py:Class"``), a library
        part (``{part = ...}``), an S-parameter file (``{touchstone = ..., ports = {...}}``), inside
        another part's model (``{covered_by = ...}``) or ``"skip"``; None removes the entry. Refused if the part's rule would then fail."""
        new = self._blocks_text(board, ref, entry)
        cfg = tomllib.loads(new)
        try:
            if self.kind() == "system":
                from quirket.system import System

                sysm = System(self.path, cfg)
                sysm.build()
                rows = [r for b, r in sysm.rows if b == board]
            else:
                from quirket import project as qp

                pr = qp.Project(self.path, cfg)
                pr.build()
                rows = pr.rows
        except Exception as e:  # noqa: BLE001 - any build error is shown in the app
            raise ValueError(f"not saved, the project would not build: {type(e).__name__}: {e}") from None
        row = next((r for r in rows if r.ref == ref), None)
        if row is None:
            raise ValueError(f"no part {ref!r}")
        skip = entry == "skip" or (isinstance(entry, dict) and ("skip" in entry or "covered_by" in entry))
        if entry is not None and not skip and not row.blocks:
            raise ValueError(f"not saved: {row.flag or 'the part got no blocks'}")
        self._write(new)
        return {"ref": ref, "rule": row.rule, "blocks": list(row.blocks)}

    def library_parts(self) -> list[dict]:
        from quirket.library import LIBRARY

        return [{"name": p.name, "description": p.description, "patterns": p.patterns}
                for p in sorted({id(p): p for p in LIBRARY.values()}.values(), key=lambda p: p.name)]

    def test_source(self, file: str) -> dict:
        from quirket.testing import test_file

        return {"file": file, "code": test_file(self.root, file).read_text(encoding="utf-8")}

    def save_test(self, file: str, code: str, base: str | None) -> dict:
        """Save a file of the project's tests. ``base``: its text as the editor opened it, None
        for a new file; a file that is not as the editor saw it is left alone."""
        from quirket.testing import test_file

        f = test_file(self.root, file)
        compile(code, file, "exec", dont_inherit=True)
        now = f.read_text(encoding="utf-8") if f.exists() else None
        if now != base:
            raise ValueError(f"{file} already exists: give the new test another name" if base is None
                             else f"{file} has changed outside this editor: copy your changes, then press Reload")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(code, encoding="utf-8", newline="\n")
        return {"file": file}

    def delete_test(self, file: str) -> dict:
        from quirket.testing import test_file

        test_file(self.root, file).unlink()
        return {"file": file}

    def save_source(self, file: str, code: str) -> dict:
        """Save edits to a block file that belongs to this project (library files are read-only)."""
        f = self._safe(file)
        compile(code, str(f), "exec")
        if not f.exists():
            raise ValueError(f"{file} does not exist")
        f.write_text(code, encoding="utf-8")
        return {"file": self._rel(f)}


def _python_board(source) -> tuple[str, str] | None:
    """``(file or module, function)`` when ``source`` names a Python board, else None (a path:
    a Windows drive letter is not a module)."""
    where, sep, fn = str(source).rpartition(":")
    if not sep or not re.fullmatch(r"[A-Za-z_]\w*", fn):
        return None
    if where.endswith(".py"):
        return where, fn
    if re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", where) and len(where) > 1:
        return where, fn
    return None


def _check_keys(ref, keys, blocks):
    if not blocks:
        raise ValueError(f"{ref} has no blocks to give parameters to")
    bad = [k for k in keys if not any(k in getattr(b, "_params", {}) for b in blocks)]
    if bad:
        names = sorted({k for b in blocks for k in getattr(b, "_params", {})})
        raise ValueError(f"{ref} has no parameter {bad[0]!r}; it has {', '.join(names)}")


def _volts(sp) -> float:
    import math

    try:
        v = float(sp.get("volts"))
    except (TypeError, ValueError):
        v = math.nan
    if not math.isfinite(v):
        raise ValueError(f"supply {sp.get('name') or '?'}: volts must be a number")
    return v


def _natural(s):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", s)]
