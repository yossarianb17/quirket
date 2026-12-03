"""What the viewer page asks for, computed from a saved result and an optional PCB.

Kept free of HTTP so it can be tested directly; ``server.py`` maps URLs onto these methods.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from quirket.io.kicad import net_name


def _r(x, nd=6):
    return round(float(x), nd)


def board_prefix(hierarchy, pcb) -> str:
    """In a system of boards (M7), the ``<board>/`` prefix of the board this PCB belongs to."""
    if not hierarchy or pcb is None or not getattr(pcb, "source", None):
        return ""
    src = Path(pcb.source).resolve()
    for name, b in hierarchy.get("boards", {}).items():
        if b.get("pcb") and Path(b["pcb"]).resolve() == src:
            return name + "/"
    return ""


class ViewerData:
    def __init__(self, result, pcb=None, title=""):
        self.res = result
        self.pcb = pcb
        self.pcb_missing: list[str] = []  # PCB files the run names that are not there
        self.title = title or result.info.get("circuit", "")
        self._digital = set(result.info["digital"])
        self._analog = [n for n in result.info["analog"] if not n.startswith("#")]
        # board net name -> simulation net name
        self.board_to_sim = {}
        rf = getattr(result, "rf", None)
        # RF rows: name -> (net, carrier); board nets link to the RF net's base name
        self._rf_rows = {name: (n, f) for name, n, f in rf.rows()} if rf is not None else {}
        self._rf_base = {}
        for name, (n, _f) in self._rf_rows.items():
            self._rf_base.setdefault(n, []).append(name)
        # extra signals saved with the run (bb:NAME rows, own time base)
        self._series = {"bb:" + n: w for n, w in getattr(result, "series", {}).items()}
        self._hier = getattr(result, "info", {}).get("hierarchy") or {}
        self.boards: dict[str, ViewerData] = {}  # a system's boards with a PCB, by name
        if pcb is not None:
            self.board_to_sim = self._map_board(pcb, board_prefix(self._hier, pcb))

    def _map_board(self, pcb, prefix: str) -> dict[str, str]:
        """Board net name -> the run's net: ``<board>/NET`` in a system, followed through the
        links that joined it to another board's net (the hierarchy's ``alias``)."""
        sim = set(self._analog) | self._digital | {"GND"} | set(self._rf_base)
        alias = self._hier.get("alias", {})
        out = {}
        for bn in set(pcb.nets.values()):
            sn = net_name(bn)
            if not bn:
                continue
            full = alias.get(prefix + sn, prefix + sn)
            if full in sim:
                out[bn] = full
            elif sn in sim:
                out[bn] = sn
        return out

    def set_boards(self, pcbs: dict, layouts: dict | None = None):
        """A system's boards: ``pcbs`` {board: Pcb}, ``layouts`` {board: layout.json part}. Each
        board gets its own view (:meth:`sub`) whose node names are the run's: ``<board>/`` and
        the links' joins put on the board's own names."""
        import copy

        alias = self._hier.get("alias", {})
        for name, pcb in pcbs.items():
            v = copy.copy(self)
            v.pcb, v.boards, v._trace_map = pcb, {}, None
            v.board_to_sim = self._map_board(pcb, name + "/")
            lay = (layouts or {}).get(name)
            v.layout_run = _rename_nodes(lay, lambda n, b=name: alias.get(f"{b}/{n}", f"{b}/{n}")
                                         if n not in ("GND", "0") else n) if lay else None
            self.boards[name] = v
        if self.boards and self.pcb is None:  # the page's default board: the first
            first = next(iter(self.boards.values()))
            self.pcb, self.board_to_sim, self.layout_run = first.pcb, first.board_to_sim, first.layout_run

    def sub(self, name: str | None):
        """The view of one board of a system (blank or unknown in a one-board run: this)."""
        if not name or not self.boards:
            return self
        if name not in self.boards:
            raise ValueError(f"no board {name!r} in this run; boards: {sorted(self.boards)}")
        return self.boards[name]

    # ---------------------------------------------------------------------------------------
    def info(self) -> dict:
        t = self.res.t
        groups = {}
        for blk, pins in self.res.blocks.items():
            for pin, net in pins.items():
                groups.setdefault(net, []).append(f"{blk}.{pin}")
        on_board = set(self.board_to_sim.values()).union(
            *(set(b.board_to_sim.values()) for b in self.boards.values()))
        nets = []
        res = self.res
        for n in self._analog:  # whole-run range, for a fixed voltage colour scale
            col = res._analog[:, res._col[n]]
            nets.append({"name": n, "kind": "analog", "pins": groups.get(n, []),
                         "board": n in on_board, "vmin": _r(col.min()), "vmax": _r(col.max())})
        for n in sorted(self._digital - set(self._analog)):
            nets.append({"name": n, "kind": "digital", "pins": groups.get(n, []),
                         "board": n in on_board, "changes": len(res.d(n).events)})
        if "GND" in on_board:  # the reference node is not a recorded column but is on boards
            nets.insert(0, {"name": "GND", "kind": "analog", "pins": groups.get("GND", []),
                            "board": True, "vmin": 0.0, "vmax": 0.0})
        currents = [n[3:] for n in self.res.info["analog"] if n.startswith("#i:")]
        rf = getattr(self.res, "rf", None)
        rf_info = None
        if rf is not None:
            hi = -np.inf
            for name, (n, f) in self._rf_rows.items():
                y = rf.dbm(n, f=f).y
                hi = max(hi, float(y.max()))
                nets.append({"name": name, "kind": "rf", "pins": groups.get(n, []),
                             "board": n in on_board, "vmin": _r(y.min(), 3),
                             "vmax": _r(y.max(), 3), "base": n, "f": f})
            rf_info = {"fc": rf.fc, "carriers": list(rf.carriers), "ports": rf.ports,
                       "z0": list(rf.z0), "f0": float(rf.f[0]), "f1": float(rf.f[-1]),
                       "states": int(rf.s.shape[0]), "base": self._rf_base,
                       "prange": [_r(hi - 60.0, 3), _r(hi, 3)]}
        for name, (w, unit) in self._series.items():
            nets.append({"name": name, "kind": "series", "pins": [], "board": False,
                         "unit": unit, "vmin": _r(w.y.min(), 4), "vmax": _r(w.y.max(), 4)})
        return {"rf": rf_info, "title": self.title, "t0": float(t[0]), "t1": float(t[-1]), "nets": nets,
                "currents": currents, "has_pcb": self.pcb is not None,
                "board_to_sim": self.board_to_sim, "meta": self.res.meta,
                "pcb_missing": self.pcb_missing,
                "pcb_name": Path(self.pcb.source).name if self.pcb is not None else "",
                "boards": [{"name": n, "pcb_name": Path(b.pcb.source).name}
                           for n, b in self.boards.items()]}

    def wave(self, net: str, t0: float, t1: float, px: int = 1000) -> dict:
        """Analog: raw points, or per-pixel min/max when denser than the screen. Digital: the
        level changes inside the window plus the level at ``t0``."""
        px = max(16, min(int(px), 8000))
        if net.startswith("i:"):
            w = self.res.i(net[2:])
            return self._analog_window(w.t, w.y, t0, t1, px, net)
        if net in self._rf_rows:
            n, f = self._rf_rows[net]
            w = self.res.rf.dbm(n, f=f)
            return self._analog_window(w.t, w.y, t0, t1, px, net)
        if net in self._series:
            w = self._series[net][0]
            return self._analog_window(w.t, w.y, t0, t1, px, net)
        if net in self._digital and net not in self._analog:
            ev = self.res.d(net).events
            before = [e for e in ev if e[0] <= t0]
            inside = [e for e in ev if t0 < e[0] <= t1]
            start = before[-1][1] if before else "Z"
            return {"net": net, "kind": "digital", "start": str(start),
                    "events": [[e[0], str(e[1])] for e in inside]}
        w = self.res.v(net)
        return self._analog_window(w.t, w.y, t0, t1, px, net)

    @staticmethod
    def _analog_window(t, y, t0, t1, px, net):
        i0 = max(0, int(np.searchsorted(t, t0, "right")) - 1)
        i1 = min(len(t), int(np.searchsorted(t, t1, "left")) + 1)
        tt, yy = t[i0:i1], y[i0:i1]
        if len(tt) <= 3 * px:
            return {"net": net, "kind": "analog", "t": tt.tolist(), "y": yy.tolist()}
        edges = np.linspace(tt[0], tt[-1], px + 1)
        starts = np.unique(np.searchsorted(tt, edges[:-1], "left"))
        starts = starts[starts < len(tt)]
        lo = np.minimum.reduceat(yy, starts)
        hi = np.maximum.reduceat(yy, starts)
        tc = tt[starts]
        return {"net": net, "kind": "minmax", "t": tc.tolist(), "lo": lo.tolist(),
                "hi": hi.tolist()}

    def values(self, t: float) -> dict:
        """Every analog net's voltage at time ``t`` (for colouring the board)."""
        res = self.res
        k = int(np.clip(np.searchsorted(res.t, t), 1, len(res.t) - 1))
        ta, tb = res.t[k - 1], res.t[k]
        f = 0.0 if tb == ta else (t - ta) / (tb - ta)
        out = {"GND": 0.0}
        for n in self._analog:
            col = res._analog[:, res._col[n]]
            out[n] = _r(col[k - 1] + f * (col[k] - col[k - 1]))
        for n in self._digital - set(self._analog):
            lv = res.d(n).at(t)
            out[n] = lv if isinstance(lv, int) else str(lv)
        rf_out = {}
        if self._rf_rows:  # dBm of every RF row, and per RF net the strongest carrier
            for name, (n, f) in self._rf_rows.items():
                w = res.rf.dbm(n, f=f)
                out[name] = _r(np.interp(t, w.t, w.y), 4)
                rf_out[n] = max(rf_out.get(n, -np.inf), out[name])
        for name, (w, _unit) in self._series.items():
            out[name] = _r(np.interp(t, w.t, w.y), 4)
        return {"t": t, "v": out, "rf": rf_out}

    def snap(self, t: float) -> dict:
        """S-parameters (dB and degrees) of the RF network in its state at time ``t``."""
        rf = getattr(self.res, "rf", None)
        if rf is None:
            return {"error": "no RF in this run"}
        k = rf.state_at(t)
        s = rf.s[k]
        db = 20 * np.log10(np.maximum(np.abs(s), 1e-15))
        deg = np.degrees(np.angle(s))
        n = s.shape[1]
        return {"t": t, "state": k, "f": rf.f.tolist(), "ports": rf.ports, "fc": rf.fc,
                "carriers": list(rf.carriers),
                "db": [[db[:, i, j].tolist() for j in range(n)] for i in range(n)],
                "deg": [[deg[:, i, j].tolist() for j in range(n)] for i in range(n)]}

    # ---------------------------------------------------------------------------------------
    def board(self) -> dict:
        if self.pcb is None:
            return {}
        p = self.pcb
        fps = []
        for f in p.footprints.values():
            pads = []
            for d in f.pads:
                pads.append({"n": d.number, "net": d.net, "x": _r(d.cx, 4), "y": _r(d.cy, 4),
                             "a": d.angle, "shape": d.shape, "w": d.w, "h": d.h,
                             "layers": d.layers, "drill": d.drill, "rr": d.roundrect_ratio,
                             "poly": [[_r(x, 4), _r(y, 4)] for x, y in d.polygon]})
            fps.append({"ref": f.ref, "value": f.value, "x": f.x, "y": f.y, "a": f.angle,
                        "layer": f.layer, "pads": pads})
        tracks = [{"net": t.net, "layer": t.layer, "w": t.width,
                   "p": [_r(t.x1, 4), _r(t.y1, 4), _r(t.x2, 4), _r(t.y2, 4)],
                   "mid": [_r(t.mid[0], 4), _r(t.mid[1], 4)] if t.mid else None}
                  for t in p.tracks]
        vias = [{"net": v.net, "x": v.x, "y": v.y, "size": v.size, "drill": v.drill,
                 "layers": v.layers} for v in p.vias]
        zones = [{"net": z.net, "layer": z.layer,
                  "polys": [[[_r(x, 3), _r(y, 3)] for x, y in poly] for poly in z.polygons]}
                 for z in p.zones]
        outline = [{"p": [t.x1, t.y1, t.x2, t.y2], "mid": list(t.mid) if t.mid else None}
                   for t in p.outline]
        xs = [q["x"] for f in fps for q in f["pads"]] + [o["p"][0] for o in outline]
        ys = [q["y"] for f in fps for q in f["pads"]] + [o["p"][1] for o in outline]
        bbox = [min(xs), min(ys), max(xs), max(ys)] if xs else [0, 0, 100, 100]
        return {"copper": p.copper, "footprints": fps, "tracks": tracks, "vias": vias,
                "zones": zones, "outline": outline, "bbox": bbox,
                "board_to_sim": self.board_to_sim, "layout": self.layout()}

    layout_run = None  # what the layout step put in this run's circuit (layout.json), if anything

    def routes(self) -> dict:
        """The run's board copper: per net its sections (circuit nodes in order along the copper,
        and the copper itself when the layout step gives it), power nets and skipped nets."""
        return self.layout_run or {}

    def plane(self, t: float, h: float | None = None) -> dict:
        """Each power net's copper potential at time ``t``, its pins held at their voltages in
        the run (`quirket.layout.plane.plane_map`), on a display grid of ``h`` mm."""
        lay = self.layout_run or {}
        if not lay.get("power") or self.pcb is None:
            return {"error": "this run has no power-plane copper (run it with Board copper: "
                             "signal traces and power planes)"}
        from quirket.layout.plane import PowerModel, plane_map

        if h is None:
            xs = [p.cx for f in self.pcb.footprints.values() for p in f.pads] or [0.0, 100.0]
            ys = [p.cy for f in self.pcb.footprints.values() for p in f.pads] or [0.0, 100.0]
            h = min(1.0, max(0.2, max(max(xs) - min(xs), max(ys) - min(ys)) / 250))
        vals = self.values(t)["v"]
        out = {}
        for net, p in lay["power"].items():
            pins = {tuple(k.split(".", 1)): n for k, n in p["pin_nodes"].items()}
            pm = PowerModel(p.get("net", net), pins, [tuple(r) for r in p["resistors"]],
                            list(p.get("notes", [])), p.get("cells", 0))
            nodes = set(pins.values()) | {pm.net}
            pin_volts = {n: float(vals[n]) for n in nodes if isinstance(vals.get(n), (int, float))}
            if not pin_volts:
                continue
            m = plane_map(self.pcb, pm, pin_volts, h)
            nominal = pin_volts.get(pm.net, max(pin_volts.values()))
            v = [c[4] for c in m["cells"]]
            out[net] = {"nominal": nominal, "layers": m["layers"], "h": m["h"],
                        "max_drop": (nominal - min(v)) if v else 0.0,
                        "cells": [[_r(c[0], 4), _r(c[1], 4), _r(c[2], 4), _r(c[3], 4), _r(c[4], 9), c[5]]
                                  for c in m["cells"]]}
        return {"t": t, "nets": out}

    def trace_map(self, start: bool = True) -> dict:
        """Per-track Z0, delay and resistance (`quirket.viewer.layoutview.TraceMap`), with
        progress while the cross-sections are being solved."""
        if self.pcb is None:
            return {"state": "error", "error": "no PCB with this result"}
        if getattr(self, "_trace_map", None) is None:
            from quirket.viewer.layoutview import TraceMap, project_root_of

            self._trace_map = TraceMap(self.pcb, project_root_of(self.pcb.source))
        return self._trace_map.get(start)

    def layout(self) -> dict:
        """Per-net routed copper from the M5 net graph (lengths in mm), and pair skews."""
        if self.pcb is None:
            return {}
        return layout_summary(self.pcb)

    def highlight(self, net: str) -> dict:
        """The board items of one simulation net (what the page highlights), for testing."""
        if self.pcb is None:
            return {}
        names = [b for b, s in self.board_to_sim.items() if s == net]
        out = {"pads": [], "tracks": 0, "vias": 0, "zones": 0}
        for b in names:
            it = self.pcb.net_items(b)
            out["pads"] += [f"{d.ref}.{d.number}" for d in it["pads"]]
            out["tracks"] += len(it["tracks"])
            out["vias"] += len(it["vias"])
            out["zones"] += len(it["zones"])
        out["pads"].sort()
        return out


def _rename_nodes(lay: dict, f) -> dict:
    """A layout.json part with every circuit node and net name passed through ``f`` (a
    system's board: its own names become the run's)."""
    out = dict(lay)
    nets = {}
    for q, m in (lay.get("nets") or {}).items():
        m = dict(m)
        m["pin_nodes"] = {k: f(n) for k, n in (m.get("pin_nodes") or m.get("pins") or {}).items()}
        m["ties"] = [[f(a), f(b)] for a, b in m.get("ties", [])]
        m["shunts"] = [[f(n), c] for n, c in m.get("shunts", [])]
        m["sections"] = [{**x, "a": f(x["a"]), "b": f(x["b"]), "nodes": [f(n) for n in x["nodes"]]}
                         for x in m.get("sections", [])]
        nets[f(q)] = m
    out["nets"] = nets
    out["skipped"] = {f(q): why for q, why in (lay.get("skipped") or {}).items()}
    out["power"] = {f(q): {**p, "net": f(p.get("net", q)),
                        "pin_nodes": {k: f(n) for k, n in (p.get("pin_nodes") or p.get("pins") or {}).items()},
                        "resistors": [[f(a), f(b), r] for a, b, r in p.get("resistors", [])]}
                    for q, p in (lay.get("power") or {}).items()}
    return out


MAX_PIN_PADS = 8  # list pin-to-pin lengths only for nets with at most this many pads


def layout_summary(pcb) -> dict:
    """Routed length, length per layer, vias and pin-to-pin paths per net; P/N pair skews."""
    from quirket.layout import build_graphs

    nets: dict[str, dict] = {}
    for name, g in build_graphs(pcb).items():
        by_layer: dict[str, float] = {}
        for seg in g.segments:
            by_layer[seg.layer] = by_layer.get(seg.layer, 0.0) + seg.length
        pads = g.pads()
        pins = []
        if 2 <= len(pads) <= MAX_PIN_PADS and not any(n.kind == "zone" for n in g.nodes.values()):
            for i, a in enumerate(pads):
                for b in pads[i + 1:]:
                    d = g.path_length(a.id, b.id)
                    pins.append([a.id, b.id, _r(d, 3) if math.isfinite(d) else None])
            pins.sort(key=lambda x: -(x[2] or 0))
        nets[name] = {"routed": _r(g.routed_length, 3),
                      "by_layer": {k: _r(v, 3) for k, v in by_layer.items()},
                      "vias": sum(n.kind == "via" for n in g.nodes.values()),
                      "pads": len(pads), "groups": len(g.components()), "pins": pins}
    pairs = []
    for name in sorted(nets):
        for pos, neg in (("_P", "_N"), ("+", "-")):
            if name.endswith(pos) and name[: -len(pos)] + neg in nets:
                n = name[: -len(pos)] + neg
                a, b = nets[name], nets[n]
                la = a["pins"][0][2] if a["pins"] else None
                lb = b["pins"][0][2] if b["pins"] else None
                pairs.append({"name": name[: -len(pos)].lstrip("/"), "p": name, "n": n,
                              "routed_skew": _r(a["routed"] - b["routed"], 3),
                              "path_skew": _r(la - lb, 3) if la is not None and lb is not None
                              else None})
    return {"nets": nets, "pairs": pairs}


def nice_step(span: float, target: int = 8) -> float:
    raw = span / max(1, target)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag
