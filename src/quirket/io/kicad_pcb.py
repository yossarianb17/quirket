"""KiCad PCB reader (``.kicad_pcb``, KiCad 6 to 8 s-expression format).

``read_pcb(path)`` returns a :class:`Pcb` with layers, stackup, nets, footprints with pads in
board coordinates, tracks, arcs, vias, zones (filled copper) and the board outline. Units are
millimetres, y pointing down, as in the file. ``crosscheck(netlist, pcb)`` compares the
schematic netlist pin by pin with the board's pads.

The board view (M4) draws from this; layout-aware simulation (M5) takes trace geometry from it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from quirket.io.kicad import Netlist, _find, _first, parse_sexpr


@dataclass
class Pad:
    ref: str
    number: str
    net: str
    x: float
    y: float
    angle: float  # degrees, absolute (includes the footprint's rotation)
    kind: str  # thru_hole | smd | connect | np_thru_hole
    shape: str  # circle | rect | oval | roundrect | trapezoid | custom
    w: float
    h: float
    layers: list[str]
    drill: float = 0.0
    roundrect_ratio: float = 0.0
    polygon: list[tuple[float, float]] = field(default_factory=list)  # custom pads, local mm
    cx: float = 0.0  # copper shape centre: the anchor moved by the drill offset
    cy: float = 0.0


@dataclass
class Footprint:
    ref: str
    value: str
    lib_id: str
    x: float
    y: float
    angle: float
    layer: str
    pads: list[Pad] = field(default_factory=list)
    # the part's body outline in board coordinates, as segments (x1, y1, x2, y2): the courtyard
    # (F/B.CrtYd), else the fab-layer outline (F/B.Fab), else empty
    body: list[tuple[float, float, float, float]] = field(default_factory=list)
    # every footprint property (Reference, Value, Datasheet, MPN...) and its (attr ...) flags
    fields: dict = field(default_factory=dict)
    attrs: list[str] = field(default_factory=list)


@dataclass
class Track:
    net: str
    layer: str
    width: float
    x1: float
    y1: float
    x2: float
    y2: float
    mid: tuple[float, float] | None = None  # set for arcs (start, mid, end)

    @property
    def length(self) -> float:
        if self.mid is None:
            return math.hypot(self.x2 - self.x1, self.y2 - self.y1)
        return _arc_length((self.x1, self.y1), self.mid, (self.x2, self.y2))


@dataclass
class Via:
    net: str
    x: float
    y: float
    size: float
    drill: float
    layers: list[str]


@dataclass
class Zone:
    net: str
    layer: str
    polygons: list[list[tuple[float, float]]]  # filled copper, one list per island


@dataclass
class UnfilledZone:
    """A copper zone with an outline but no fill in the file (KiCad saves fills only after a
    zone fill): the copper it stands for is missing from the board as read."""

    net: str
    layers: list[str]
    name: str = ""


@dataclass
class Pcb:
    source: str
    version: str
    layers: dict[int, str]
    copper: list[str]
    stackup: list[dict]
    nets: dict[int, str]
    footprints: dict[str, Footprint]
    tracks: list[Track]
    vias: list[Via]
    zones: list[Zone]
    outline: list[Track]  # Edge.Cuts lines and arcs (net "")
    unfilled: list[UnfilledZone] = field(default_factory=list)  # zones the file has not filled
    thickness: float | None = None  # mm, (general (thickness ...)): the board's
    stackup_source: str = ""  # where ``stackup`` came from when not the file ("" : the file)

    def net_items(self, net: str) -> dict[str, list]:
        """Every pad, track, via and zone of one net (the highlight set)."""
        return {"pads": [p for f in self.footprints.values() for p in f.pads if p.net == net],
                "tracks": [t for t in self.tracks if t.net == net],
                "vias": [v for v in self.vias if v.net == net],
                "zones": [z for z in self.zones if z.net == net]}

    def routed_length(self, net: str) -> float:
        return sum(t.length for t in self.tracks if t.net == net)


# ---------------------------------------------------------------------------------------------
def _num(node, key, i=1, default=0.0):
    for item in _find(node, key):
        return float(item[i]) if len(item) > i else default
    return default


def _xy(node, key):
    for item in _find(node, key):
        return float(item[1]), float(item[2])
    return 0.0, 0.0


def _at(node):
    for item in _find(node, "at"):
        return float(item[1]), float(item[2]), float(item[3]) if len(item) > 3 else 0.0
    return 0.0, 0.0, 0.0


def _strings(node, key):
    for item in _find(node, key):
        return [str(x) for x in item[1:] if isinstance(x, str)]
    return []


def _arc_points(g):
    """Start, mid and end of an arc. KiCad 6 on writes ``start mid end``; KiCad 4 and 5 wrote
    ``(start centre) (end first point) (angle sweep in degrees)``, swept clockwise on the
    page (y down)."""
    if next(_find(g, "mid"), None) is not None or next(_find(g, "angle"), None) is None:
        return _xy(g, "start"), _xy(g, "mid"), _xy(g, "end")
    (cx, cy), (x, y), sweep = _xy(g, "start"), _xy(g, "end"), _num(g, "angle")

    def turn(deg):
        t = math.radians(deg)
        dx, dy = x - cx, y - cy
        return cx + dx * math.cos(t) - dy * math.sin(t), cy + dx * math.sin(t) + dy * math.cos(t)

    return (x, y), turn(sweep / 2), turn(sweep)


def _arc_length(a, m, b):
    (x1, y1), (x2, y2), (x3, y3) = a, m, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return math.hypot(x3 - x1, y3 - y1)
    ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1) + (x3**2 + y3**2) * (y1 - y2)) / d
    uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3) + (x3**2 + y3**2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    t1, t2, t3 = (math.atan2(y - uy, x - ux) for x, y in (a, m, b))
    sweep = (t3 - t1) % (2 * math.pi)
    if not ((t2 - t1) % (2 * math.pi) < sweep):
        sweep = 2 * math.pi - sweep
    return r * sweep


def to_board(fx, fy, fangle, x, y):
    """Footprint-local point to board coordinates (KiCad: y down, angle counter-clockwise)."""
    t = math.radians(fangle)
    c, s = math.cos(t), math.sin(t)
    return fx + x * c + y * s, fy - x * s + y * c


def _net_of(node, nets):
    for item in _find(node, "net"):
        if len(item) > 2:
            return str(item[2])
        if len(item) > 1:
            return nets.get(int(item[1]), "")
    return ""


def _ref(fp):
    for t in _find(fp, "fp_text"):  # KiCad 6/7
        if len(t) > 2 and t[1] == "reference":
            return str(t[2])
    for p in _find(fp, "property"):  # KiCad 8
        if len(p) > 2 and p[1] == "Reference":
            return str(p[2])
    return ""


def _value(fp):
    for t in _find(fp, "fp_text"):
        if len(t) > 2 and t[1] == "value":
            return str(t[2])
    for p in _find(fp, "property"):
        if len(p) > 2 and p[1] == "Value":
            return str(p[2])
    return ""


def _poly(node):
    pts = next(_find(node, "pts"), [])
    return [(float(p[1]), float(p[2])) for p in _find(pts, "xy")]


def _body(fp, fx, fy, fa) -> list[tuple[float, float, float, float]]:
    """Courtyard segments of a footprint in board coordinates; the fab outline if it has no
    courtyard. Circles and arcs become short chords."""
    def segs_on(kind):
        out = []
        pt = lambda x, y: to_board(fx, fy, fa, x, y)
        for g in fp[1:]:
            if not (isinstance(g, list) and g and str(g[0]).startswith("fp_")):
                continue
            layer = _first(g, "layer", "")
            if not str(layer).endswith(kind):
                continue
            tag = g[0]
            if tag == "fp_line":
                a, b = pt(*_xy(g, "start")), pt(*_xy(g, "end"))
                out.append((*a, *b))
            elif tag == "fp_rect":
                (x1, y1), (x2, y2) = _xy(g, "start"), _xy(g, "end")
                c = [pt(x1, y1), pt(x2, y1), pt(x2, y2), pt(x1, y2)]
                out += [(*c[i], *c[(i + 1) % 4]) for i in range(4)]
            elif tag == "fp_poly":
                ps = [pt(x, y) for x, y in _poly(g)]
                out += [(*ps[i], *ps[(i + 1) % len(ps)]) for i in range(len(ps))] if len(ps) > 1 else []
            elif tag == "fp_circle":
                (cx, cy), (ex, ey) = _xy(g, "center"), _xy(g, "end")
                r = math.hypot(ex - cx, ey - cy)
                ps = [pt(cx + r * math.cos(k * math.pi / 8), cy + r * math.sin(k * math.pi / 8)) for k in range(16)]
                out += [(*ps[i], *ps[(i + 1) % 16]) for i in range(16)]
            elif tag == "fp_arc":
                a, m, b = (pt(*q) for q in _arc_points(g))
                out += [(*a, *m), (*m, *b)]
        return out
    return segs_on("CrtYd") or segs_on("Fab")


def read_pcb(path) -> Pcb:
    tree = parse_sexpr(Path(path).read_text())
    if not (isinstance(tree, list) and tree and tree[0] == "kicad_pcb"):
        raise ValueError(f"{path}: not a KiCad PCB file")
    layers: dict[int, str] = {}
    copper: list[str] = []
    for sec in _find(tree, "layers"):
        for item in sec[1:]:
            if isinstance(item, list) and len(item) >= 3:
                layers[int(item[0])] = str(item[1])
                if str(item[1]).endswith(".Cu"):
                    copper.append(str(item[1]))
    stackup = []
    for setup in _find(tree, "setup"):
        for st in _find(setup, "stackup"):
            for ly in _find(st, "layer"):
                d = {"name": str(ly[1])}
                for item in ly[2:]:
                    if isinstance(item, list) and len(item) > 1:
                        v = item[1]
                        try:
                            v = float(v)
                        except ValueError:
                            pass
                        d[str(item[0])] = v
                stackup.append(d)
    nets = {int(n[1]): str(n[2]) for n in _find(tree, "net") if len(n) > 2}

    fps: dict[str, Footprint] = {}
    for fp in (*_find(tree, "footprint"), *_find(tree, "module")):  # module: KiCad 4 and 5
        ref = _ref(fp)
        fx, fy, fa = _at(fp)
        f = Footprint(ref, _value(fp), str(fp[1]), fx, fy, fa, _first(fp, "layer", ""))
        for pd in _find(fp, "pad"):
            px, py, pa = _at(pd)
            x, y = to_board(fx, fy, fa, px, py)
            size = next(_find(pd, "size"), [None, 0, 0])
            drill = next(_find(pd, "drill"), None)
            dval, cx, cy = 0.0, x, y
            if drill is not None:
                nums = [float(v) for v in drill[1:] if isinstance(v, str) and _isnum(v)]
                dval = nums[0] if nums else 0.0
                off = next(_find(drill, "offset"), None)
                if off is not None:  # shape centre = anchor + offset, in the pad's own frame
                    cx, cy = to_board(x, y, pa, float(off[1]), float(off[2]))
            poly = []
            for prim in _find(pd, "primitives"):
                for gp in _find(prim, "gr_poly"):
                    poly = _poly(gp)
            f.pads.append(Pad(ref, str(pd[1]), _net_of(pd, nets), x, y, pa, str(pd[2]),
                              str(pd[3]), float(size[1]), float(size[2]),
                              _strings(pd, "layers"), dval, _num(pd, "roundrect_rratio"), poly,
                              cx, cy))
        f.body = _body(fp, fx, fy, fa)
        f.fields = {str(p[1]): str(p[2]) for p in _find(fp, "property") if len(p) > 2}
        f.attrs = [str(a) for at in _find(fp, "attr") for a in at[1:] if isinstance(a, str)]
        key = ref if ref and ref not in fps else f"{ref or '?'}@{fx:.3f},{fy:.3f}"
        fps[key] = f

    tracks, outline = [], []
    for seg in _find(tree, "segment"):
        (x1, y1), (x2, y2) = _xy(seg, "start"), _xy(seg, "end")
        tracks.append(Track(_net_of(seg, nets), _first(seg, "layer", ""), _num(seg, "width"),
                            x1, y1, x2, y2))
    for arc in _find(tree, "arc"):
        (x1, y1), m, (x2, y2) = _arc_points(arc)
        tracks.append(Track(_net_of(arc, nets), _first(arc, "layer", ""), _num(arc, "width"),
                            x1, y1, x2, y2, m))
    for kind in ("gr_line", "gr_arc"):
        for g in _find(tree, kind):
            if _first(g, "layer") != "Edge.Cuts":
                continue
            if kind == "gr_arc":
                (x1, y1), m, (x2, y2) = _arc_points(g)
            else:
                (x1, y1), (x2, y2), m = _xy(g, "start"), _xy(g, "end"), None
            outline.append(Track("", "Edge.Cuts", 0.0, x1, y1, x2, y2, m))
    vias = []
    for v in _find(tree, "via"):
        x, y = _xy(v, "at")
        vias.append(Via(_net_of(v, nets), x, y, _num(v, "size"), _num(v, "drill"),
                        _strings(v, "layers")))
    zones, unfilled = [], []
    for z in _find(tree, "zone"):
        net = _net_of(z, nets) or str(_first(z, "net_name", ""))
        by_layer: dict[str, list] = {}
        for fpoly in _find(z, "filled_polygon"):
            by_layer.setdefault(_first(fpoly, "layer", ""), []).append(_poly(fpoly))
        for ly, polys in by_layer.items():
            zones.append(Zone(net, ly, polys))
        if not by_layer and not next(_find(z, "keepout"), None) and _first(z, "fill") != "yes":
            layers = _strings(z, "layers") or [str(_first(z, "layer", ""))]
            unfilled.append(UnfilledZone(net, layers, str(_first(z, "name", "") or "")))
    version = str(_first(tree, "version", ""))
    thickness = None
    for g in _find(tree, "general"):
        try:
            thickness = float(_first(g, "thickness", None))
        except (TypeError, ValueError):
            pass
    return Pcb(str(path), version, layers, copper, stackup, nets, fps, tracks, vias, zones,
               outline, unfilled, thickness)


def _isnum(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------------------------
@dataclass
class CrossCheck:
    missing_on_board: list[str]  # schematic parts with no footprint
    extra_on_board: list[str]  # footprints with pads but no schematic part
    pin_mismatch: list[tuple[str, str, str, str]]  # (ref, pin, schematic net, board net)
    missing_pads: list[tuple[str, str, str]]  # (ref, pin, schematic net) with no such pad
    shorts: list[tuple[str, list[str]]] = field(default_factory=list)  # board net, sch nets

    @property
    def clean(self) -> bool:
        return not (self.missing_on_board or self.extra_on_board or self.pin_mismatch
                    or self.missing_pads or self.shorts)

    def report(self) -> str:
        if self.clean:
            return "schematic and board agree"
        out = []
        if self.missing_on_board:
            out.append("on schematic, not on board: " + ", ".join(self.missing_on_board))
        if self.extra_on_board:
            out.append("on board, not on schematic: " + ", ".join(self.extra_on_board))
        for ref, pin, a, b in self.pin_mismatch:
            out.append(f"{ref} pin {pin}: schematic net {a!r}, board net {b!r}")
        for ref, pin, a in self.missing_pads:
            out.append(f"{ref} pin {pin} (net {a!r}): no such pad on the footprint")
        for b, ns in self.shorts:
            out.append(f"board net {b!r} joins schematic nets {', '.join(ns)}")
        return "\n".join(out)


def board_only(f) -> bool:
    """A footprint with no schematic symbol: marked board-only (KiCad 6 on), or still carrying
    pcbnew's placeholder reference ``REF**`` (holes and logos placed on the board in KiCad 5)."""
    return "board_only" in f.attrs or "*" in f.ref


def _unconnected(name: str) -> bool:
    return not name or name.startswith(("unconnected-", "Net-("))


def crosscheck(nl: Netlist, pcb: Pcb) -> CrossCheck:
    """Compare schematic pin nets with board pad nets.

    Nets are compared by connectivity, not only by name: each schematic net is matched to the
    board net that most of its pins land on, so auto-named nets (``Net-(R1-Pad2)``) that KiCad
    names differently on the two sides still match.
    """
    sch_parts = {r for r in nl.components if not r.startswith("#")}
    on_board = {f.ref for f in pcb.footprints.values() if f.ref}
    # footprints with at least one connected pad (fiducials and holes are board-only by design)
    board_parts = {f.ref for f in pcb.footprints.values()
                    if f.ref and not board_only(f) and any(p.net for p in f.pads)}
    missing = sorted(sch_parts - on_board)
    extra = sorted(board_parts - sch_parts)
    pads: dict[tuple[str, str], str] = {}
    for f in pcb.footprints.values():
        for p in f.pads:
            if p.number:
                pads.setdefault((f.ref, p.number), p.net)
    # best board net for each schematic net
    votes: dict[str, dict[str, int]] = {}
    for ref, comp in nl.components.items():
        for pin, net in comp.pins.items():
            if (ref, pin) in pads:
                v = votes.setdefault(net, {})
                v[pads[(ref, pin)]] = v.get(pads[(ref, pin)], 0) + 1
    best = {n: max(v, key=v.get) for n, v in votes.items()}
    mismatch, nopad = [], []
    for ref in sorted(sch_parts & board_parts):
        for pin, net in sorted(nl.components[ref].pins.items()):
            if (ref, pin) not in pads:
                if not _unconnected(net):
                    nopad.append((ref, pin, net))
                continue
            bnet = pads[(ref, pin)]
            if net.startswith("unconnected-") and (not bnet or bnet.startswith("unconnected-")):
                continue
            if bnet != best.get(net) or (net != bnet and not _unconnected(net)):
                mismatch.append((ref, pin, net, bnet))
    owners: dict[str, list[str]] = {}
    for n, b in best.items():
        if b and not b.startswith("unconnected-"):
            owners.setdefault(b, []).append(n)
    shorts = [(b, sorted(ns)) for b, ns in sorted(owners.items()) if len(ns) > 1]
    return CrossCheck(missing, extra, mismatch, nopad, shorts)


def netlist_from_pcb(path):
    """The netlist a KiCad PCB holds, for a board with no exported netlist: one component per
    footprint (value, footprint, properties; a ``dnp`` or ``exclude_from_sim`` attribute kept as
    a field) wired by its pads' nets. Board-only footprints (no schematic symbol: fiducials,
    holes) and pads with no net are left off. The PCB has no symbol
    library names, so mapping goes by reference, value and fields."""
    from quirket.io.kicad import Component, Netlist

    pcb = read_pcb(path)
    comps, nets = {}, {}
    for key, f in pcb.footprints.items():
        if not f.ref or "@" in key or f.ref.startswith("#") or board_only(f):
            continue
        fields = {k: v for k, v in f.fields.items() if k not in ("Reference", "Value", "Footprint")}
        if "exclude_from_sim" in f.attrs:
            fields["exclude_from_sim"] = "1"
        if "dnp" in f.attrs:
            fields["DNP"] = "1"
        c = Component(f.ref, f.value, f.lib_id, fields=fields)
        for pd in f.pads:
            if pd.net:
                c.pins[pd.number] = pd.net
                if (f.ref, pd.number) not in nets.setdefault(pd.net, []):
                    nets[pd.net].append((f.ref, pd.number))
        comps[f.ref] = c
    return Netlist(str(path), comps, nets, "from the PCB")
