"""The app's actions, as the local server calls them (M7 stage B).

``AppState`` holds the open workspace. ``get(path, query)`` and ``post(path, body)`` take the
part of the URL after ``/api/app/`` and return plain JSON-able data; a ValueError becomes a
400 with its message, which the page shows as it is.
"""

from __future__ import annotations

from pathlib import Path

from quirket import trust
from quirket.app.store import write_json
from quirket.app.workspace import Workspace
from quirket.testing import test_file

EDITS = {"add_board": "import board {name}", "remove_board": "remove board {name}",
         "add_link": "link {from} to {to}", "remove_link": "remove a link", "save_block": "block for {ref}",
         "save_source": "edit {file}", "save_test": "edit {file}", "delete_test": "remove {file}", "upload": "add files to imports/{folder}", "set_run": "run settings",
         "set_board_params": "parameters of {board}", "set_part_params": "parameters of {ref}",
         "set_supplies": "supplies", "save_toml": "edit quirket.toml", "map_part": "model of {ref}",
         "set_bench": "test bench {name}", "save_bench": "test bench {old}",
         "delete_bench": "remove test bench {name}"}


def _label(action, body):
    try:
        return EDITS[action].format(**{k: v for k, v in body.items() if isinstance(v, (str, int))})
    except (KeyError, IndexError):
        return EDITS[action].split(" {")[0]


def _read(p: Path):
    return p.read_bytes() if p.is_file() else None


def app_home() -> Path:
    return trust.home()


class AppState:
    def __init__(self, path=""):
        from quirket.app.runs import Runs

        self.ws: Workspace | None = None
        self.runs = Runs()
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        if path:
            self._open(Workspace(path))

    def _open(self, ws: Workspace):
        self.ws = ws
        trust.set_scope(ws.root)
        self.undo_stack, self.redo_stack = [], []
        if ws.path.exists():
            remember(ws.path)

    # undo ----------------------------------------------------------------------------------
    def _watched(self, action, body) -> set[Path]:
        ws = self._need()
        files = {Path(f) for f in ws.toml_files()}
        if action in ("save_block", "save_source"):
            files.add(ws._safe(str(body["file"])))
        if action in ("save_test", "delete_test"):
            files.add(test_file(ws.root, str(body["file"])))
        if action == "upload":
            files |= {Path(f) for f in upload_targets(ws.root, str(body["folder"]), body["files"])}
        return files

    def _edit(self, action, body, fn):
        files = self._watched(action, body)
        before = {f: _read(f) for f in files}
        res = fn()
        files |= {Path(f) for f in self._need().toml_files()}  # a first import makes the system file
        after = {f: _read(f) for f in files}
        changed = {str(f): (before.get(f), after[f]) for f in files if before.get(f) != after[f]}
        if changed:
            self.undo_stack.append({"label": _label(action, body), "files": changed})
            del self.undo_stack[:-100]
            self.redo_stack.clear()
        return res

    def _step(self, src, dst, which):
        if not src:
            raise ValueError(f"nothing to {which}")
        e = src[-1]
        k = 1 if which == "undo" else 0  # the contents each file should have now
        for f, pair in e["files"].items():
            if _read(Path(f)) != pair[k]:
                raise ValueError(f"cannot {which} '{e['label']}': {Path(f).name} has changed since")
        for f, pair in e["files"].items():
            data = pair[1 - k]
            p = Path(f)
            if data is None:
                p.unlink(missing_ok=True)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
        dst.append(src.pop())
        return {"done": which, "label": e["label"], **self.history()}

    def history(self) -> dict:
        return {"undo": self.undo_stack[-1]["label"] if self.undo_stack else None,
                "redo": self.redo_stack[-1]["label"] if self.redo_stack else None}

    def _need(self) -> Workspace:
        if self.ws is None:
            raise ValueError("no project open: open a folder first")
        return self.ws

    def get(self, action: str, q: dict) -> dict:
        if action == "model":
            if self.ws is None:
                return {"kind": "none", "boards": [], "links": [], "classes": {}}
            return self._need().model()
        if action == "template":
            return self._need().block_template(q["board"], q["ref"])
        if action == "library":
            return library()
        if action == "parts":
            return {"parts": self._need().library_parts()}
        if action == "tests":
            from quirket.app.runs import all_tests

            return all_tests(self.ws.path if self.ws else None)
        if action == "runs":
            return {"runs": self.runs.library(self._need().path) if self.ws else []}
        if action == "run":
            return self.runs.get(self._need().path, q["id"])
        if action == "history":
            return self.history()
        if action == "touchstone":
            return self._need().touchstone_info(q["file"])
        if action == "pcb":  # only a PCB that a board of this project names
            from quirket.app.model import pcb_drawing

            b = next((x for x in self._need().model()["boards"] if x["name"] == q.get("board")), None)
            if not b or not b.get("pcb"):
                raise ValueError(f"board {q.get('board')!r} has no PCB")
            return pcb_drawing(Path(b["pcb"]))
        if action == "start":
            return {"recent": recent(), "examples": examples()}
        if action == "test_starts":
            from quirket.app.skeletons import all_

            return all_()
        if action == "test_source":
            return self._need().test_source(q["file"])
        if action == "toml":
            ws = self._need()
            return {"files": [{"path": f, "text": Path(f).read_text(encoding="utf-8") if Path(f).exists() else ""}
                              for f in ws.toml_files()]}
        raise ValueError(f"unknown action {action!r}")

    def post(self, action: str, body: dict) -> dict:
        if action == "open":
            p = Path(str(body["path"])).expanduser()
            if p.suffix == ".toml":
                p = p.parent
            if not p.is_dir():
                if body.get("create") and not p.exists():
                    p.mkdir(parents=True)
                    trust.add(p)  # made here, by this user: nothing in it is anyone else's
                else:
                    raise ValueError(f"{p} is not a folder")
            self._open(Workspace(p))
            return {"path": str(self.ws.path), "kind": self.ws.kind()}
        if action == "trust":  # the user's answer to a TrustError
            f = trust.add(str(body["folder"]))
            return {"trusted": str(f)}
        ws = self._need()
        if action in ("save_block", "save_source"):
            trust.require_folder(ws._safe(str(body["file"])).parent, Path(str(body["file"])).name)
        if action in ("save_test", "delete_test"):
            trust.require_file(test_file(ws.root, str(body["file"])), ws.root)
        if action == "test_check":  # what the text being written defines; nothing written or run
            from quirket.testing import read

            test_file(ws.root, str(body["file"]))
            return {"tests": read(str(body["file"]), str(body["code"]))}
        if action in EDITS:
            res = self._edit(action, body, lambda: self._do(ws, action, body))
            if action == "add_board":
                remember(ws.path)
            return {**(res or {"ok": True}), "history": self.history()}
        if action == "undo":
            return self._step(self.undo_stack, self.redo_stack, "undo")
        if action == "redo":
            return self._step(self.redo_stack, self.undo_stack, "redo")
        if action == "cancel":
            return self.runs.cancel(str(body["id"]))
        if action == "report":
            from quirket.app.report import write_report

            man = self.runs.get(ws.path, str(body["id"]))
            if man.get("status") == "running":
                raise ValueError("the run is still going; make its report when it finishes")
            f = write_report(Path(man["dir"]))
            return {"file": str(f), "html": f.read_text(encoding="utf-8")}
        if action == "bench_preview":  # nothing written: the page's live view of a bench
            from quirket.app.workspace import bench_preview

            return bench_preview(body.get("spec"), body.get("text"), ws.path)
        if action == "bench_text":
            return {"text": ws.bench_text(str(body["name"]))}
        if action == "run":
            if ws.kind() == "empty":
                raise ValueError("nothing to run: import a board first")
            return self.runs.start(ws.path, str(body["test"]), dict(body.get("params") or {}))
        raise ValueError(f"unknown action {action!r}")

    @staticmethod
    def _do(ws: Workspace, action: str, body: dict):
        if action == "add_board":
            return ws.add_board(str(body["source"]), body.get("name") or None)
        if action == "remove_board":
            return ws.remove_board(str(body["name"]))
        if action == "add_link":
            return ws.add_link(str(body["from"]), str(body["to"]), body.get("pins") or None,
                               body.get("via") or None)
        if action == "remove_link":
            return ws.remove_link(int(body["index"]))
        if action == "save_block":
            return ws.save_block(str(body["board"]), str(body["ref"]), str(body["file"]),
                                 str(body["cls"]), str(body["code"]))
        if action == "upload":
            return upload(ws.root, str(body["folder"]), body["files"])
        if action == "save_source":
            return ws.save_source(str(body["file"]), str(body["code"]))
        if action == "save_test":
            base = body.get("base")
            return ws.save_test(str(body["file"]), str(body["code"]), None if base is None else str(base))
        if action == "delete_test":
            return ws.delete_test(str(body["file"]))
        if action == "set_run":
            return ws.set_table("[run]", run_values(body["values"]))
        if action == "set_board_params":
            return ws.set_board_params(str(body["board"]), parse_values(body["params"]))
        if action == "set_part_params":
            return ws.set_part_params(body.get("board") or None, str(body["ref"]), parse_values(body["values"]))
        if action == "set_supplies":
            return ws.set_supplies(body.get("board") or None, list(body["supplies"]))
        if action == "set_bench":
            d = body.get("default")
            return ws.set_bench(str(body["name"]), dict(body.get("values") or {}),
                                dict(body.get("drive") or {}), None if d is None else bool(d))
        if action == "save_bench":
            d = body.get("default")
            return ws.save_bench_text(str(body["text"]), str(body.get("old") or ""),
                                      None if d is None else bool(d))
        if action == "delete_bench":
            return ws.delete_bench(str(body["name"]))
        if action == "save_toml":
            return ws.save_toml(str(body["file"]), str(body["text"]))
        if action == "map_part":
            return ws.map_part(body.get("board") or None, str(body["ref"]), part_entry(body))
        raise ValueError(f"unknown action {action!r}")


def part_entry(body: dict):
    """The ``[blocks]`` entry the Parts panel asks for: kind part, touchstone, covered, skip or
    none."""
    kind = str(body.get("kind", ""))
    if kind == "part":
        return {"part": str(body["part"])}
    if kind == "touchstone":
        ports = {str(k): str(v).strip() for k, v in dict(body.get("ports") or {}).items() if str(v).strip()}
        return {"touchstone": str(body["file"]), **({"ports": ports} if ports else {})}
    if kind == "skip":
        reason = str(body.get("reason") or "").strip()
        return {"skip": reason} if reason else "skip"
    if kind == "covered":
        return {"covered_by": str(body["by"])}
    if kind == "none":
        return None
    raise ValueError(f"unknown model kind {kind!r}")


def parse_value(v):
    """A form value as TOML reads it (``1e-6``, ``true``, ``[1, 2]``, ``"x"``); else the text."""
    import tomllib

    if not isinstance(v, str):
        return v
    t = v.strip()
    if t == "":
        return None
    try:
        return tomllib.loads(f"x = {t}")["x"]
    except tomllib.TOMLDecodeError:
        return t


def parse_values(d: dict) -> dict:
    return {str(k): parse_value(v) for k, v in dict(d).items()}


RUN_KEYS = {"stop": float, "method": str, "reltol": float, "abstol_v": float,
            "abstol_i": float, "max_step": float, "first_step": float}


def run_values(d: dict) -> dict:
    """``[run]`` settings from the form: numbers checked, "auto" stop kept, blanks removed."""
    out = {}
    for k, v in dict(d).items():
        if k not in RUN_KEYS:
            raise ValueError(f"[run] has no setting {k!r}; settings: {', '.join(RUN_KEYS)}")
        v = parse_value(v)
        if v is None or (k == "stop" and v == "auto"):
            out[k] = v
            continue
        if RUN_KEYS[k] is float:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                raise ValueError(f"{k}: give a positive number (got {v!r})")
            v = float(v)
        elif k == "method" and v not in ("trap", "gear2"):
            raise ValueError(f"method: trap or gear2 (got {v!r})")
        out[k] = v
    return out


def remember(path: Path, keep: int = 8):
    import json

    f = app_home() / "recent.json"
    try:
        items = json.loads(f.read_text()) if f.exists() else []
    except (OSError, ValueError):
        items = []
    p = str(Path(path).resolve().parent)
    items = [p] + [x for x in items if x != p]
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        write_json(f, items[:keep])
    except OSError:
        pass


def recent() -> list[dict]:
    import json

    f = app_home() / "recent.json"
    try:
        items = json.loads(f.read_text()) if f.exists() else []
    except (OSError, ValueError):
        return []
    return [{"path": p, "name": Path(p).name} for p in items if (Path(p) / "quirket.toml").exists()]


EXAMPLES = [("examples/revc_system", "Rev C as a system of boards (nine boards, eight cable links)"),
            ("boards/rs422_uart_revC", "Rev C, one KiCad board with far-end fixtures"),
            ("examples/m1_channel", "One RS-422 channel (checked against ngspice)")]


def examples() -> list[dict]:
    """Example projects shipped in the source tree (absent from an installed package)."""
    import quirket

    root = Path(quirket.__file__).resolve().parents[2]
    return [{"path": str(root / rel), "name": Path(rel).name, "about": about}
            for rel, about in EXAMPLES if (root / rel / "quirket.toml").exists()]


MAX_UPLOAD = 200_000_000


def upload_targets(root: Path, folder: str, files: list) -> list[Path]:
    import re

    name = re.sub(r"[^A-Za-z0-9_.-]", "_", folder).strip("._") or "board"
    base = (root / "imports" / name).resolve()
    out = []
    for f in files:
        rel = str(f["path"]).replace("\\", "/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if not parts or any(p == ".." for p in parts):
            raise ValueError(f"{rel}: not a file name")
        dest = base.joinpath(*parts).resolve()
        if base not in dest.parents:
            raise ValueError(f"{rel}: outside the import folder")
        out.append(dest)
    return out


def upload(root: Path, folder: str, files: list) -> dict:
    """Copy files dropped on the page into ``<workspace>/imports/<folder>/`` (browsers do not
    give the page real paths). Names are checked so nothing lands outside that folder."""
    import base64

    base = upload_targets(root, folder, [{"path": "x"}])[0].parent
    total, out = 0, []
    for f, dest in zip(files, upload_targets(root, folder, files), strict=True):
        data = base64.b64decode(f["data"])
        total += len(data)
        if total > MAX_UPLOAD:
            raise ValueError("more than 200 MB dropped; add the board by its path instead")
        out.append((dest, data))
    for dest, data in out:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return {"dir": str(base), "files": len(out)}


def library() -> dict:
    """The blocks Quirket ships, by module, for the Parts screen's library list."""
    import inspect

    from quirket import blocks, bridges, rf
    from quirket.core.block import Block

    out = {}
    for mod in (blocks, bridges, rf):
        names = sorted(n for n, v in vars(mod).items()
                       if inspect.isclass(v) and issubclass(v, Block) and v is not Block)
        out[mod.__name__] = names
    return out
