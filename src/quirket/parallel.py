"""Independent runs on several cores, as many as the user allows.

Quirket never takes every core by itself: the number of worker processes is the ``--jobs``
setting (or ``QUIRKET_JOBS``), 1 when neither is given; ``auto`` is every core but two. Each
worker's numeric libraries (BLAS, OpenMP) run one thread, so ``jobs`` is the number of cores
used. Workers are started fresh (the ``spawn`` method), as on Windows, so a run behaves the same
on any machine. A GPU, when present, is used through :func:`quirket.core.batch.array_module`
(``QUIRKET_DEVICE``), independently of this.

Decision: vault/Milestones/M6-rf/Decisions/RF - harmonic balance.md.
"""

from __future__ import annotations

import multiprocessing as mp
import os
from concurrent.futures import ProcessPoolExecutor, as_completed

THREAD_VARS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
               "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS")
_SPARE = 2  # cores ``auto`` leaves to the rest of the machine


def resolve_jobs(jobs=None) -> int:
    """The number of worker processes: ``jobs`` (an int, or ``"auto"``), else ``QUIRKET_JOBS``,
    else 1. Never more than the machine's cores."""
    if jobs is None or jobs == "":
        jobs = os.environ.get("QUIRKET_JOBS", "1")
    cores = os.cpu_count() or 1
    if str(jobs).strip().lower() == "auto":
        return max(1, cores - _SPARE)
    try:
        n = int(jobs)
    except ValueError:
        raise ValueError(f"jobs must be a whole number or 'auto', not {jobs!r}") from None
    if n < 1:
        raise ValueError("jobs must be at least 1")
    return min(n, cores)


def single_threaded_libraries() -> None:
    """Hold BLAS and OpenMP to one thread in this process (before numpy is first imported)."""
    for k in THREAD_VARS:
        os.environ.setdefault(k, "1")


def _init_worker() -> None:
    single_threaded_libraries()


def run_all(fn, items, jobs=None, on_done=None) -> list:
    """``[fn(item) for item in items]`` on up to ``jobs`` processes (in order of ``items``).
    ``fn`` must be a module-level function and the items picklable. ``on_done(index, value)``
    is called as each finishes. With one job (or one item) everything runs in this process.
    An exception in any item is raised here once the others have finished."""
    items = list(items)
    n = min(resolve_jobs(jobs), max(1, len(items)))
    out = [None] * len(items)
    if n == 1:
        for k, it in enumerate(items):
            out[k] = fn(it)
            if on_done:
                on_done(k, out[k])
        return out
    saved = {k: os.environ.get(k) for k in THREAD_VARS}
    for k in THREAD_VARS:  # the workers inherit this environment when they start
        os.environ[k] = "1"
    try:
        with ProcessPoolExecutor(n, mp_context=mp.get_context("spawn"),
                                 initializer=_init_worker) as pool:
            futs = {pool.submit(fn, it): k for k, it in enumerate(items)}
            err = None
            for f in as_completed(futs):
                k = futs[f]
                try:
                    out[k] = f.result()
                except Exception as e:  # noqa: BLE001  (finish the rest, then raise)
                    err = err or e
                    continue
                if on_done:
                    on_done(k, out[k])
            if err is not None:
                raise err
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return out
