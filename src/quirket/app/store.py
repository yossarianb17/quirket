"""JSON files the app keeps, written whole or not at all.

Windows refuses to replace or open a file while another program (a second app, a virus scanner,
the search indexer) has it open, so both directions retry for a moment before giving up."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path


def _retry(fn, tries: int = 8, wait: float = 0.02):
    for k in range(tries):
        try:
            return fn()
        except PermissionError:
            if k == tries - 1:
                raise
            time.sleep(wait * 2**k)  # 2.5 s in all


def write_json(path: Path, data) -> None:
    """Replace ``path`` with ``data``: readers see the old file or the new one, never a part."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=1, default=str))
        f.flush()
        os.fsync(f.fileno())
    _retry(lambda: os.replace(tmp, path))


def read_json(path: Path):
    return json.loads(_retry(lambda: Path(path).read_text(encoding="utf-8")))
