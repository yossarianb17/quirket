"""Which folders' Python the app may run.

A Quirket project can hold its own Python (blocks, fixtures, stimulus, boards), and Python can
do anything the user can. So the app and the viewer run a project's Python only after the user
has said, once per folder on this computer, that they trust it. Opening a folder runs none of
it. This is a gate, not a sandbox: code in a trusted folder has the user's full rights.

The gate is off in plain library use and for ``quirket run`` (there the user named the project
to run). :func:`guard` turns it on for the process; the app's server does, and passes it on to
the processes its runs use (:func:`env`).

- Trusting a folder covers the files in it and its subfolders, except ``imports/``, where
  files dropped on the page land: each folder there is trusted on its own.
- A ``module:name`` outside Quirket is code like any other, so it needs the project's folder
  to be trusted. Quirket's own blocks, boards and the projects it ships need no trust.
"""

from __future__ import annotations

import os
from pathlib import Path

from quirket.app.store import read_json, write_json

ENV = "QUIRKET_GUARD"
IMPORTS = "imports"

_on = False
_scope: Path | None = None  # the workspace the app has open: what the user is asked to trust


class TrustError(ValueError):
    """Python the user has not said they trust. ``folder``: what to trust to run it."""

    def __init__(self, folder: Path, what: str):
        self.folder = Path(folder)
        self.what = what
        super().__init__(f"{what} is Python in a folder you have not trusted yet: {folder}")

    def info(self) -> dict:
        return {"folder": str(self.folder), "what": self.what}


def home() -> Path:
    return Path(os.environ.get("QUIRKET_HOME") or Path.home() / ".quirket")


def guard(on: bool = True) -> None:
    global _on, _scope
    _on = on
    if not on:
        _scope = None


def set_scope(root) -> None:
    global _scope
    _scope = Path(root).resolve() if root else None


def env() -> dict:
    """What a run's process needs in its environment to have the same gate."""
    return {ENV: str(_scope or "")} if _on else {}


def from_env() -> None:
    if ENV in os.environ:
        guard()
        set_scope(os.environ[ENV])


def _store() -> Path:
    return home() / "trusted.json"


def folders() -> list[Path]:
    """The trusted folders. A file that cannot be read counts as none."""
    try:
        items = read_json(_store())
    except (OSError, ValueError):
        return []
    return [Path(x) for x in items if isinstance(x, str)] if isinstance(items, list) else []


def add(folder) -> Path:
    """Trust ``folder`` on this computer."""
    f = Path(folder).resolve()
    if not f.is_dir():
        raise ValueError(f"{f} is not a folder")
    if f == f.parent or f == Path.home().resolve():
        raise ValueError(f"{f} holds far more than one project: trust the project's own folder")
    have = folders()
    if f not in have:
        _store().parent.mkdir(parents=True, exist_ok=True)
        write_json(_store(), [*map(str, have), str(f)])
    return f


def _shipped(path: Path) -> bool:
    """In Quirket's package, or in the example projects of its source tree."""
    import quirket

    pkg = Path(quirket.__file__).resolve().parent
    if path.is_relative_to(pkg):
        return True
    src = pkg.parents[1]
    return pkg.parent.name == "src" and any(path.is_relative_to(src / d) for d in ("boards", "examples"))


def _covers(folder: Path, path: Path) -> bool:
    if not path.is_relative_to(folder):
        return False
    rel = path.relative_to(folder).parts
    return IMPORTS not in rel  # dropped files: trusted folder by folder


def trusted(path) -> bool:
    p = Path(path).resolve()
    return _shipped(p) or any(_covers(f, p) for f in folders())


def _ask(path: Path, root: Path) -> Path:
    """The folder to ask about for a file (or a project folder)."""
    for base in (_scope, root):
        if base is not None and path.is_relative_to(base):
            rel = path.relative_to(base).parts
            if IMPORTS in rel:
                k = rel.index(IMPORTS)
                return base.joinpath(*rel[:k + 2]) if len(rel) > k + 2 or path.is_dir() else path.parent
            return base
    return path if path.is_dir() else path.parent


def require_file(path, root) -> None:
    """Before a project's Python file runs."""
    p, r = Path(path).resolve(), Path(root).resolve()
    if _on and not trusted(p):
        raise TrustError(_ask(p, r), p.name)


def require_folder(folder, what: str) -> None:
    """Before Python is written to, or run on behalf of, a project folder."""
    f = Path(folder).resolve()
    if _on and not trusted(f):
        raise TrustError(_ask(f, f), what)


def _is_block(obj) -> bool:
    import inspect

    from quirket.core.block import Block

    return inspect.isclass(obj) and issubclass(obj, Block)


def load_module_attr(spec: str, root):
    """What ``package.module:name`` in a project file names. Untrusted, only Quirket's own
    blocks and boards: nothing else is imported or handed over to be called."""
    import importlib

    mod, _, attr = spec.partition(":")
    if not mod or not attr:
        raise ValueError(f"{spec!r}: expected 'module:name'")
    free = not _on or trusted(root)
    if not free and not (mod == "quirket" or mod.startswith("quirket.")):
        raise TrustError(_ask(Path(root).resolve(), Path(root).resolve()), spec)
    obj = getattr(importlib.import_module(mod), attr)
    board = mod.startswith("quirket.boards.") and getattr(obj, "__module__", "") == mod
    if not free and not _is_block(obj) and not board:
        raise TrustError(_ask(Path(root).resolve(), Path(root).resolve()), spec)
    return obj


def key() -> str:
    """This user's secret for the app's server: kept in their own Quirket folder, so a page or
    program that cannot read their files cannot use the server."""
    import secrets

    f = home() / "server.key"
    try:
        k = f.read_text(encoding="ascii").strip()
        if len(k) >= 32:
            return k
    except (OSError, ValueError):
        pass
    k = secrets.token_urlsafe(32)
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as out:
            out.write(k)
    except OSError:
        pass  # good for this start only
    return k
