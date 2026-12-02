"""The app's actions, as the local server calls them (M7 stage B).

``AppState`` holds the open workspace. ``get(path, query)`` and ``post(path, body)`` take the
part of the URL after ``/api/app/`` and return plain JSON-able data; a ValueError becomes a
400 with its message, which the page shows as it is.
"""

from __future__ import annotations

from pathlib import Path

from quirket.app.workspace import Workspace


class AppState:
    def __init__(self, path=""):
        from quirket.app.runs import Runs

        self.ws: Workspace | None = Workspace(path) if path else None
        self.runs = Runs()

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
        if action == "tests":
            from quirket.app.runs import TESTS

            return TESTS
        if action == "runs":
            return {"runs": self.runs.library(self._need().path) if self.ws else []}
        if action == "run":
            return self.runs.get(self._need().path, q["id"])
        raise ValueError(f"unknown action {action!r}")

    def post(self, action: str, body: dict) -> dict:
        if action == "open":
            p = Path(str(body["path"])).expanduser()
            if p.suffix == ".toml":
                p = p.parent
            if not p.is_dir():
                if body.get("create") and not p.exists():
                    p.mkdir(parents=True)
                else:
                    raise ValueError(f"{p} is not a folder")
            self.ws = Workspace(p)
            return {"path": str(self.ws.path), "kind": self.ws.kind()}
        ws = self._need()
        if action == "add_board":
            return ws.add_board(str(body["source"]), body.get("name") or None)
        if action == "remove_board":
            ws.remove_board(str(body["name"]))
            return {"ok": True}
        if action == "add_link":
            return ws.add_link(str(body["from"]), str(body["to"]), body.get("pins") or None,
                               body.get("via") or None)
        if action == "remove_link":
            ws.remove_link(int(body["index"]))
            return {"ok": True}
        if action == "save_block":
            return ws.save_block(str(body["board"]), str(body["ref"]), str(body["file"]),
                                 str(body["cls"]), str(body["code"]))
        if action == "run":
            if ws.kind() == "empty":
                raise ValueError("nothing to run: import a board first")
            return self.runs.start(ws.path, str(body["test"]), dict(body.get("params") or {}))
        if action == "upload":
            return upload(ws.root, str(body["folder"]), body["files"])
        if action == "save_source":
            return ws.save_source(str(body["file"]), str(body["code"]))
        raise ValueError(f"unknown action {action!r}")


MAX_UPLOAD = 200_000_000


def upload(root: Path, folder: str, files: list) -> dict:
    """Copy files dropped on the page into ``<workspace>/imports/<folder>/`` (browsers do not
    give the page real paths). Names are checked so nothing lands outside that folder."""
    import base64
    import re

    name = re.sub(r"[^A-Za-z0-9_.-]", "_", folder).strip("._") or "board"
    base = (root / "imports" / name).resolve()
    total, out = 0, []
    for f in files:
        rel = str(f["path"]).replace("\\", "/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if not parts or any(p == ".." for p in parts):
            raise ValueError(f"{rel}: not a file name")
        dest = base.joinpath(*parts).resolve()
        if base not in dest.parents:
            raise ValueError(f"{rel}: outside the import folder")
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
