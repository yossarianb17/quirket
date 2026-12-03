"""Paths written in project files."""

from __future__ import annotations

import os
from pathlib import Path


def relative(path, base) -> str:
    """``path`` relative to the folder ``base``, with forward slashes; the full path where there
    is no relative one (Windows: the two are on different drives)."""
    p = Path(path).resolve()
    try:
        return Path(os.path.relpath(p, base)).as_posix()
    except ValueError:
        return p.as_posix()
