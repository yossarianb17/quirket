"""Layout views for the Board tab (M7 stage H).

- `TraceMap`: per track of the PCB, its cross-section kind and line values (Z0, delay and DC
  resistance per mm) from the M5 cross-section solver, for the impedance, delay and resistance
  colour maps and the hover readout. Solving every distinct cross-section takes a while on a
  real board, so it runs on a thread, reports progress and shares the project's line cache
  (``runs/layout_lines.json``, the file a ``[layout]`` run writes) both ways.
- `EmptyResult`: a stand-in result so the viewer can show a board before anything has run.

Decision: vault/Milestones/M7-app/Decisions/App - layout views.md.
"""

from __future__ import annotations

import dataclasses
import json
import threading
from pathlib import Path

import numpy as np

SAVE_EVERY = 10  # write the line cache after this many new cross-sections


def project_root_of(pcb_source: str | None) -> Path | None:
    """The folder holding the quirket.toml above a PCB file, if any."""
    if not pcb_source:
        return None
    p = Path(pcb_source).resolve().parent
    for d in (p, *p.parents):
        if (d / "quirket.toml").exists():
            return d
    return None


def _stackup_key(st) -> str:  # the same key as quirket.project.Project._line_cache
    return repr([(x.name, x.kind, x.t, x.er, x.tan_d) for x in st.layers])


def _cache_file(root: Path) -> Path:
    return root / "runs" / "layout_lines.json"


def load_lines(root: Path | None, st) -> dict:
    """Solved cross-sections saved for this stackup (the project's line cache)."""
    from quirket.layout.stackup import LineParams
    from quirket.project import Project

    if root is None:
        return {}
    try:
        d = json.loads(_cache_file(root).read_text())
    except (OSError, ValueError):
        return {}
    if d.get("version") != Project.LINE_CACHE_VERSION or d.get("stackup") != _stackup_key(st):
        return {}
    return {tuple(e["key"]): LineParams(**e["params"]) for e in d.get("lines", [])}


def save_lines(root: Path | None, st, cache: dict) -> None:
    from quirket.project import Project

    if root is None:
        return
    merged = {**load_lines(root, st), **cache}  # a run may have added lines meanwhile
    path = _cache_file(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "version": Project.LINE_CACHE_VERSION, "stackup": _stackup_key(st),
            "lines": [{"key": list(k), "params": dataclasses.asdict(v)} for k, v in merged.items()]}))
        tmp.replace(path)
    except OSError:
        pass  # read-only checkout: the map still works, only slower next time


def _r(x, nd):
    return None if x is None else round(float(x), nd)


def track_row(pcb, st, t, cache: dict) -> dict:
    """One track's cross-section and per-mm values (ps/mm, mohm/mm), as the page shows them."""
    from quirket.layout.graph import Segment
    from quirket.layout.stackup import RHO_CU, cross_section, line_params

    seg = Segment(t.net, t.layer, t.width, "", "", t.length, t.x1, t.y1, t.x2, t.y2, t.mid)
    xs = cross_section(pcb, st, seg)
    lp = line_params(st, xs, cache)
    thick = st.copper(t.layer).t if st.layers else 0.035  # mm
    r_dc = lp.r_dc if lp else RHO_CU / (t.width * thick * 1e-6)  # ohm/m = mohm/mm
    return {"kind": xs.kind, "planes": [xs.plane_above, xs.plane_below],
            "cover": _r(xs.coverage, 2), "len": _r(t.length, 3),
            "z0": _r(lp.z0, 2) if lp else None,
            "td": _r(lp.delay * 1e9, 3) if lp else None,  # s/m to ps/mm
            "er": _r(lp.eps_eff, 3) if lp else None,
            "r": _r(r_dc, 3)}


class TraceMap:
    """Line values of every track of one PCB, worked out on a thread."""

    def __init__(self, pcb, root: Path | None = None):
        self.pcb, self.root = pcb, root
        self.state, self.done, self.error = "idle", 0, ""
        self.total = len(pcb.tracks)
        self.rows: list | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self.state in ("running", "done"):
                return
            self.state, self.done, self.error = "running", 0, ""
        threading.Thread(target=self._work, daemon=True).start()

    def compute(self) -> list:
        """The whole map, on the calling thread (tests and validation)."""
        self.state = "running"
        self._work()
        if self.state == "error":
            raise RuntimeError(self.error)
        return self.rows

    def _work(self) -> None:
        from quirket.layout.stackup import Stackup

        try:
            st = Stackup.from_pcb(self.pcb)
            cache = load_lines(self.root, st)
            known = len(cache)
            rows = []
            for i, t in enumerate(self.pcb.tracks):
                rows.append(track_row(self.pcb, st, t, cache) if t.net else None)
                self.done = i + 1
                if len(cache) - known >= SAVE_EVERY:
                    save_lines(self.root, st, cache)
                    known = len(cache)
            save_lines(self.root, st, cache)
            self.rows = rows
            self.state = "done"
        except Exception as e:  # noqa: BLE001 - shown on the page
            self.state, self.error = "error", f"{type(e).__name__}: {e}"

    def get(self, start: bool = True) -> dict:
        if start:
            self.start()
        out = {"state": self.state, "done": self.done, "total": self.total, "error": self.error}
        if self.state == "done":
            out["tracks"] = self.rows
            vals = {k: [r[k] for r in self.rows if r and r[k] is not None] for k in ("z0", "td", "r")}
            # colour scale: 2nd to 98th percentile, so a few odd tracks (a stub over a plane
            # edge, a wide pad entry) do not wash out the rest; the extremes are given too
            out["range"] = {k: [float(np.percentile(v, 2)), float(np.percentile(v, 98))] if v else None
                            for k, v in vals.items()}
            out["extremes"] = {k: [min(v), max(v)] if v else None for k, v in vals.items()}
        return out


class EmptyResult:
    """No run yet: the viewer shows the board only."""

    def __init__(self, title: str = ""):
        self.t = np.array([0.0, 1e-6])
        self.info = {"analog": [], "digital": [], "circuit": title}
        self.meta = {"board_only": True}
        self.blocks: dict = {}
        self._col: dict = {}
        self._analog = np.zeros((2, 0))
        self.stop = 1e-6
        self.rf = None
        self.series: dict = {}

    def v(self, net):
        raise KeyError(net)

    def d(self, net):
        raise KeyError(net)
