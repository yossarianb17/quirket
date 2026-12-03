"""What the viewer server is showing, and loading another project or result into it.

``Session.load(path)`` accepts a project (a folder holding ``quirket.toml``, or the ``.toml``
itself), which it runs and saves to ``<project>/runs/<name>.qres``, or a saved ``.qres``. Runs
happen on a background thread; the page polls ``status()`` and reloads when ``version`` moves.
"""

from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path

from quirket.trust import TrustError


def open_result(qres, pcb=None, title=""):
    """A ViewerData for a saved result, linked to ``pcb`` or the PCB the run recorded."""
    from quirket.io.kicad_pcb import read_pcb
    from quirket.results import load
    from quirket.viewer.data import ViewerData

    res = load(qres)
    pcb_path = pcb or res.meta.get("pcb") or None
    board = read_pcb(pcb_path) if pcb_path and Path(pcb_path).exists() else None
    data = ViewerData(res, board, title=title or Path(qres).stem)
    lay = Path(qres).with_name("layout.json")  # board copper of an app run (M7 stage H)
    layout = None
    if lay.exists() and Path(qres).name == "result.qres":
        import json

        layout = json.loads(lay.read_text())
    boards = (res.info.get("hierarchy") or {}).get("boards", {})
    pcbs = {n: read_pcb(b["pcb"]) for n, b in boards.items()
            if not pcb and b.get("pcb") and Path(b["pcb"]).exists()}
    if pcbs:  # a system of boards: one view per board with a PCB
        data.set_boards(pcbs, (layout or {}).get("boards"))
    elif layout is not None:
        data.layout_run = layout
    return data


def resolve(path: str) -> tuple[str, Path]:
    """("result", file) or ("project", quirket.toml); ValueError explains anything else."""
    p = Path(path).expanduser()
    if not p.exists():
        raise ValueError(f"{p} does not exist")
    if p.is_file() and p.suffix == ".qres":
        return "result", p
    if p.is_file() and p.suffix == ".toml":
        return "project", p
    if p.is_dir() and (p / "quirket.toml").exists():
        return "project", p / "quirket.toml"
    if p.is_file() and p.suffix in (".kicad_pro", ".kicad_sch", ".kicad_pcb", ".net"):
        p = p.parent
    if p.is_dir() and (p / "quirket.toml").exists():
        return "project", p / "quirket.toml"
    if p.is_dir() and any(p.glob("*.kicad_pro")) and (p.parent / "quirket.toml").exists():
        return "project", p.parent / "quirket.toml"  # the KiCad files sit in a subfolder
    if p.is_dir() and any(p.glob("*.kicad_pro")):
        raise ValueError(f"{p} is a KiCad project without a quirket.toml. Add one beside it to "
                         "say what powers the board and what plugs into it, then open it again.")
    raise ValueError(f"{p}: open a folder with a quirket.toml, a .toml file or a .qres file")


class Session:
    def __init__(self, data=None, path: str = ""):
        self.data = data
        self.version = 0
        self.path = path
        self.state = "ready" if data is not None else "empty"
        self.message = ""
        self.started = 0.0
        self.trust = None  # what to trust to open the last project, if that is what stopped it
        self._lock = threading.Lock()

    def status(self) -> dict:
        busy = self.state == "running"
        return {"state": self.state, "message": self.message, "path": self.path,
                "version": self.version, "trust": self.trust,
                "elapsed": round(time.time() - self.started, 1) if busy else None}

    def load(self, path: str, board: bool = False) -> dict:
        """``board``: show a .kicad_pcb on its own, before anything has run (M7 stage H)."""
        with self._lock:
            if self.state == "running":
                return {"error": "a run is already in progress"}
            try:
                if board:
                    target = Path(path).expanduser()
                    if target.suffix != ".kicad_pcb" or not target.is_file():
                        raise ValueError(f"{target}: not a .kicad_pcb file")
                    kind = "board"
                else:
                    kind, target = resolve(path)
            except ValueError as e:
                self.state, self.message = ("ready" if self.data else "empty"), ""
                return {"error": str(e)}
            self.state, self.message, self.started = "running", f"loading {target.name}", time.time()
            self.path = str(path)
        threading.Thread(target=self._work, args=(kind, target), daemon=True).start()
        return self.status()

    def _work(self, kind, target):
        try:
            if kind == "project":
                from quirket.project import load as load_project

                pr = load_project(target)
                self.message = f"running {pr.root.name}"
                out = pr.root / "runs" / f"{pr.root.name}.qres"
                out.parent.mkdir(parents=True, exist_ok=True)
                pr.run(save_to=out)
                data = open_result(out, pr.file("pcb"), title=pr.root.name)
            elif kind == "board":
                from quirket.io.kicad_pcb import read_pcb
                from quirket.viewer.data import ViewerData
                from quirket.viewer.layoutview import EmptyResult

                data = ViewerData(EmptyResult(target.stem), read_pcb(target), title=target.stem)
            else:
                data = open_result(target)
            with self._lock:
                self.data, self.state, self.message, self.trust = data, "ready", "", None
                self.version += 1
        except Exception as e:  # noqa: BLE001 - shown to the person in the page
            traceback.print_exc()
            with self._lock:
                self.state = "error"
                self.trust = e.info() if isinstance(e, TrustError) else None
                self.message = f"{type(e).__name__}: {e}"


def list_dir(path: str = "") -> dict:
    """One folder for the page's Browse dialog: sub-folders (projects marked), .toml, .qres and
    KiCad project files. An empty path starts in the home folder; on Windows the drives are
    listed too."""
    import os
    import re
    import string

    p = Path(path).expanduser() if path else Path.home()
    if p.is_file():
        p = p.parent
    p = p.resolve()
    if not p.is_dir():
        raise ValueError(f"{p} is not a folder")
    items = []
    try:
        entries = sorted(p.iterdir(), key=lambda e: e.name.lower())
    except PermissionError as e:
        raise ValueError(f"cannot read {p}: permission denied") from e
    for e in entries:
        if e.name.startswith((".", "$")) or e.name in ("__pycache__", "node_modules"):
            continue
        try:
            if e.is_dir():
                kind = "project" if (e / "quirket.toml").exists() else (
                    "kicad" if any(e.glob("*.kicad_pro")) else "dir")
                items.append({"name": e.name, "path": str(e), "kind": kind})
            elif e.suffix in (".qres", ".toml", ".kicad_pro", ".net", ".csv") or re.fullmatch(r"\.s\d+p", e.suffix.lower()):
                items.append({"name": e.name, "path": str(e), "kind": e.suffix[1:].lower()})
        except OSError:
            continue
    drives = []
    if os.name == "nt":
        drives = [f"{d}:\\" for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
    parent = str(p.parent) if p.parent != p else ""
    return {"path": str(p), "parent": parent, "home": str(Path.home()), "drives": drives,
            "is_project": (p / "quirket.toml").exists(), "items": items}
