"""Signal-integrity checks on a run: setup and hold of data against a clock, and eye masks
around clock edges. They read waveforms (analog nets: a level is valid only outside the
``vil``..``vih`` band) or digital traces (a level is valid from its change on; X and Z are
never valid), so the same check runs on an ideal logic run and on one with board copper.

``setup_hold(clock, data, t_setup, t_hold, ...)`` -> :class:`TimingReport`: per sampling edge,
the setup slack (edge - t_setup - end of the last data transition before it) and the hold
slack (start of the next transition - edge - t_hold); negative slack is a violation.

``eye_mask(clock, data, mask, ...)`` -> :class:`MaskReport`: the data folded on the clock edges,
and every trace point inside the mask polygon (times relative to the edge, volts).
Decision: vault/Milestones/M8-mixed-signal/Decisions/SI - timing checks.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np

from quirket.core.waveform import DigitalTrace, Waveform


def _edges(clock, edge="rise", vth=None) -> np.ndarray:
    d = {"rise": +1, "fall": -1, "both": 0}[edge]
    if isinstance(clock, DigitalTrace):
        return np.asarray(clock.edges(d), dtype=float)
    if vth is None:
        vth = 0.5 * (float(np.min(clock.y)) + float(np.max(clock.y)))
    return np.asarray(clock.crossings(vth, d), dtype=float)


def unstable(data, vil=None, vih=None) -> list[tuple[float, float]]:
    """Intervals where ``data`` holds no valid level: inside the vil..vih band (analog), or
    at a change / while X or Z (digital; a change is a zero-length interval)."""
    if isinstance(data, DigitalTrace):
        out, t_bad = [], None
        for t, v in data.events:
            if v in (0, 1):
                if t_bad is not None:
                    out.append((t_bad, t))
                    t_bad = None
                else:
                    out.append((t, t))
            elif t_bad is None:
                t_bad = t
        if t_bad is not None:
            out.append((t_bad, np.inf))
        if out and out[0][0] == out[0][1] == data.events[0][0]:
            out = out[1:]  # the initial level is not a transition
        return out
    if vil is None or vih is None:
        lo, hi = float(np.min(data.y)), float(np.max(data.y))
        vil = lo + 0.3 * (hi - lo) if vil is None else vil
        vih = lo + 0.7 * (hi - lo) if vih is None else vih
    ts = np.sort(np.concatenate([data.crossings(vil), data.crossings(vih)]))
    bounds = np.concatenate([[data.t[0]], ts, [data.t[-1]]])
    out = []
    for a, b in pairwise(bounds):
        if b <= a:
            continue
        v = float(data.at(0.5 * (a + b)))
        if vil < v < vih:
            if out and abs(out[-1][1] - a) < 1e-18:
                out[-1] = (out[-1][0], b)
            else:
                out.append((float(a), float(b)))
    return out


@dataclass
class TimingReport:
    edges: np.ndarray
    setup: np.ndarray  # slack per edge, s (inf: no transition before)
    hold: np.ndarray  # slack per edge, s (inf: no transition after)
    t_setup: float = 0.0
    t_hold: float = 0.0
    names: list = field(default_factory=list)

    @property
    def worst_setup(self) -> float:
        return float(np.min(self.setup)) if self.setup.size else np.inf

    @property
    def worst_hold(self) -> float:
        return float(np.min(self.hold)) if self.hold.size else np.inf

    @property
    def violations(self) -> list[tuple[float, str, float]]:
        """(edge time, "setup" or "hold", slack) for every negative slack."""
        out = [(float(t), "setup", float(s)) for t, s in zip(self.edges, self.setup) if s < 0]
        out += [(float(t), "hold", float(h)) for t, h in zip(self.edges, self.hold) if h < 0]
        return sorted(out)

    @property
    def passed(self) -> bool:
        return not self.violations

    def summary(self) -> dict:
        return {"edges": int(self.edges.size), "worst_setup": self.worst_setup,
                "worst_hold": self.worst_hold, "violations": len(self.violations),
                "t_setup": self.t_setup, "t_hold": self.t_hold}


def setup_hold(clock, data, t_setup=0.0, t_hold=0.0, edge="rise", vth_clock=None, vil=None,
               vih=None, window=None) -> TimingReport:
    """Setup and hold slack of ``data`` (one waveform or trace, or a list: the worst of them
    at each edge) at every ``edge`` of ``clock`` ("rise", "fall", "both"; DDR is "both").
    ``window`` (t0, t1) keeps only edges inside it (skip start-up or idle clocks)."""
    datas = data if isinstance(data, (list, tuple)) else [data]
    edges = _edges(clock, edge, vth_clock)
    if window is not None:
        edges = edges[(edges >= window[0]) & (edges <= window[1])]
    setup = np.full(edges.size, np.inf)
    hold = np.full(edges.size, np.inf)
    for d in datas:
        iv = unstable(d, vil, vih)
        starts = np.array([a for a, _ in iv]) if iv else np.zeros(0)
        ends = np.array([b for _, b in iv]) if iv else np.zeros(0)
        for k, te in enumerate(edges):
            j = int(np.searchsorted(starts, te, side="right")) - 1  # last start at or before te
            if j >= 0:
                setup[k] = min(setup[k], te - t_setup - ends[j])
            if j + 1 < starts.size:
                hold[k] = min(hold[k], starts[j + 1] - te - t_hold)
            if j >= 0 and ends[j] > te:  # transition straddles the edge
                hold[k] = min(hold[k], -t_hold - (ends[j] - te))
    names = [getattr(d, "name", "") for d in datas]
    return TimingReport(edges, setup, hold, float(t_setup), float(t_hold), names)


def _inside(px, py, poly) -> np.ndarray:
    """Points inside a polygon (even-odd rule)."""
    x, y = np.asarray(poly, dtype=float).T
    inside = np.zeros(px.shape, dtype=bool)
    j = len(x) - 1
    for i in range(len(x)):
        cond = (y[i] > py) != (y[j] > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            xc = (x[j] - x[i]) * (py - y[i]) / (y[j] - y[i]) + x[i]
        inside ^= cond & (px < xc)
        j = i
    return inside


@dataclass
class MaskReport:
    edges: np.ndarray
    offsets: np.ndarray  # s, relative to each edge
    traces: np.ndarray  # (edges, offsets) volts
    hits: list  # (edge time, offset, volts) inside the mask

    @property
    def passed(self) -> bool:
        return not self.hits

    def summary(self) -> dict:
        return {"edges": int(self.edges.size), "hits": len(self.hits)}


def rect_mask(t0, t1, v_lo, v_hi) -> list[tuple[float, float]]:
    """A rectangular keep-out: from t0 to t1 around the edge, between v_lo and v_hi."""
    return [(t0, v_lo), (t1, v_lo), (t1, v_hi), (t0, v_hi)]


def eye_mask(clock, data: Waveform, mask, edge="rise", vth_clock=None, span=None, n=400,
             window=None) -> MaskReport:
    """Fold ``data`` on each ``edge`` of ``clock`` over ``span`` (t0, t1) around it (default:
    the mask's own time extent) and report every sample inside ``mask`` (polygon of (t, V)
    with t relative to the edge)."""
    edges = _edges(clock, edge, vth_clock)
    if window is not None:
        edges = edges[(edges >= window[0]) & (edges <= window[1])]
    poly = np.asarray(mask, dtype=float)
    t0, t1 = span if span is not None else (poly[:, 0].min(), poly[:, 0].max())
    offs = np.linspace(t0, t1, n)
    keep = (edges + t0 >= data.t[0]) & (edges + t1 <= data.t[-1])
    edges = edges[keep]
    tr = data.at(edges[:, None] + offs[None, :]) if edges.size else np.zeros((0, n))
    hits = []
    if edges.size:
        ins = _inside(np.broadcast_to(offs, tr.shape), tr, poly)
        for k, j in zip(*np.nonzero(ins)):
            hits.append((float(edges[k]), float(offs[j]), float(tr[k, j])))
    return MaskReport(edges, offs, tr, hits)
