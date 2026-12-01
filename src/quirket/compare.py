"""Waveform comparison metrics used by the validation runs (tolerances stated by the caller)."""

from __future__ import annotations

import numpy as np

from quirket.core.waveform import Waveform


def tube_error(test: Waveform, ref: Waveform, dt: float, t0=None, t1=None, n_shift=41) -> float:
    """Largest |test - ref| after letting ``test`` slide up to +/- ``dt`` in time at each sample.

    This separates voltage error from edge-timing error: a sample on a fast edge is not
    penalised for a timing difference already covered by the edge-time tolerance.
    """
    t0 = ref.t[0] if t0 is None else t0
    t1 = ref.t[-1] if t1 is None else t1
    m = (ref.t >= t0) & (ref.t <= t1)
    tr, yr = ref.t[m], ref.y[m]
    shifts = np.linspace(-dt, dt, n_shift)
    err = np.full(len(tr), np.inf)
    for s in shifts:
        err = np.minimum(err, np.abs(test.at(tr + s) - yr))
    # also slide the reference: captures a step between reference samples
    for s in shifts:
        err = np.minimum(err, np.abs(test.at(tr) - ref.at(tr + s)))
    return float(err.max()) if len(err) else 0.0


def plain_error(test: Waveform, ref: Waveform, t0=None, t1=None) -> float:
    t0 = ref.t[0] if t0 is None else t0
    t1 = ref.t[-1] if t1 is None else t1
    m = (ref.t >= t0) & (ref.t <= t1)
    return float(np.max(np.abs(test.at(ref.t[m]) - ref.y[m]))) if m.any() else 0.0


def edge_errors(test: Waveform, ref: Waveform, level: float, t0=None, t1=None,
                min_sep: float = 0.0):
    """Pair up ``level`` crossings of test and ref; return (max |dt|, n_ref, n_test).

    Crossings closer than ``min_sep`` to the previous one are merged (ringing around the level).
    """

    def cross(w):
        c = w.crossings(level)
        if t0 is not None:
            c = c[c >= t0]
        if t1 is not None:
            c = c[c <= t1]
        if min_sep and len(c):
            keep = [c[0]]
            for x in c[1:]:
                if x - keep[-1] >= min_sep:
                    keep.append(x)
            c = np.array(keep)
        return c

    cr, ct = cross(ref), cross(test)
    if len(cr) != len(ct):
        return float("inf"), len(cr), len(ct)
    if not len(cr):
        return 0.0, 0, 0
    return float(np.max(np.abs(cr - ct))), len(cr), len(ct)
