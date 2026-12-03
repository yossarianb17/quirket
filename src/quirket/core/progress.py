"""How far a transient is, for whoever watches it (the app's run process).

The engine calls :func:`report` at every accepted step; nothing happens unless a watcher is set
with :func:`watch`. A watcher only looks: it cannot change or stop a run, so one that raises is
dropped and the run carries on."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager

_watcher: Callable[[float, float, int], None] | None = None


@contextmanager
def watch(fn: Callable[[float, float, int], None]):
    """Call ``fn(t, stop, steps)`` at every accepted step of transients run inside the block."""
    global _watcher
    old, _watcher = _watcher, fn
    try:
        yield
    finally:
        _watcher = old


def report(t: float, stop: float, steps: int) -> None:
    global _watcher
    if _watcher is not None:
        try:
            _watcher(t, stop, steps)
        except Exception:  # noqa: BLE001 - watching never fails a run
            _watcher = None
