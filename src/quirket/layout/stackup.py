"""Board stackup and per-segment cross-sections (M5 stage B).

`Stackup.from_pcb` reads the KiCad stackup (copper and dielectric thicknesses, er, tan d; solder
mask thickness). `cross_section(pcb, seg)` builds the 2D geometry seen by one track segment at
its midpoint:

* reference planes: the nearest copper layer above and below whose fill (any net: ground and
  power pours both carry return current) covers the point; layers in between without fill are
  plain dielectric;
* same-layer fill beside the trace (coplanar ground), found by casting rays square to the
  segment to the nearest fill edge of another net, up to ``COPLANAR_MAX`` away;
* solder mask over an outer layer: by default a uniform layer of its thickness above the copper
  level, air beside the traces (the earlier model). With ``mask_fill`` set, the mask follows
  the traces instead (:func:`quirket.layout.xsection.mask_regions`: 0 a conformal coat, 1 the
  gaps filled to the trace tops, between the two a part of the trace height). KiCad gives no
  er for mask here, so ``ER_MASK`` is used unless the stackup says;
* etched tracks (``etch``): the edge away from the dielectric the copper was laminated to is
  ``etch * t`` narrower on each side (top width ``w - 2 etch t`` on an outer layer; on an inner
  layer the foot is on the thicker neighbouring dielectric, usually the core).

A board with no stackup in its file (common for boards made by script) gets KiCad's default
for its copper count (:func:`default_stackup`), with a note saying so; a project can give the
stackup the fab confirmed instead, from a file (:func:`read_stackup_file`, ``[layout]
stackup = "stackup.toml"``).

Other nets' tracks nearby are left out; coupling comes in stage D.
Units: the PCB file's mm in, metres out of `geometry()` for the solver.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from quirket.io.kicad_pcb import Pcb
from quirket.layout.graph import Segment, _in_poly
from quirket.layout.xsection import Geometry, Rect

ER_MASK = 3.3  # typical LPI solder mask (KiCad's default); not given in the rev C stackup
# KiCad's default stackup (pcbnew's BOARD_STACKUP default list): 35 um copper on every layer,
# 10 um mask (er 3.3) both sides, FR4 (er 4.5, tan d 0.02) splitting what is left of the
# board thickness (1.6 mm unless the file says) equally between the copper layers
DEFAULT_CU, DEFAULT_MASK, DEFAULT_ER, DEFAULT_TAN_D, DEFAULT_THICKNESS = 0.035, 0.01, 4.5, 0.02, 1.6
COPLANAR_MAX = 1.0  # mm: fill further than this from the trace edge is ignored
MM = 1e-3


@dataclass
class Layer:
    name: str
    kind: str  # copper | dielectric | mask
    t: float  # mm
    er: float = 1.0
    tan_d: float = 0.0
    z_top: float = 0.0  # mm below the top surface (top of the board = 0)

    @property
    def z_bot(self) -> float:
        return self.z_top + self.t


def default_stackup(copper: list[str], thickness: float | None = None) -> list[dict]:
    """KiCad's default stackup for these copper layers (top first), as the PCB file's stackup
    entries (name, type, thickness mm, epsilon_r, loss_tangent)."""
    if not copper:
        return []
    th = float(thickness or DEFAULT_THICKNESS)
    n = len(copper)
    diel = (th - n * DEFAULT_CU) / (n - 1) if n > 1 else th - DEFAULT_CU
    if diel <= 0:
        raise ValueError(f"a {th:g} mm board cannot hold {n} copper layers of {DEFAULT_CU} mm")
    out = [{"name": "F.Mask", "type": "Top Solder Mask", "thickness": DEFAULT_MASK,
            "epsilon_r": ER_MASK}]
    for k, cu in enumerate(copper):
        out.append({"name": cu, "type": "copper", "thickness": DEFAULT_CU})
        if k < n - 1:
            out.append({"name": f"dielectric {k + 1}", "type": "core" if k % 2 == 0 else
                        "prepreg", "thickness": diel, "epsilon_r": DEFAULT_ER,
                        "loss_tangent": DEFAULT_TAN_D})
    out.append({"name": "B.Mask", "type": "Bottom Solder Mask", "thickness": DEFAULT_MASK,
                "epsilon_r": ER_MASK})
    return out


STACKUP_KINDS = {"copper", "dielectric", "mask"}


STACKUP_OPTIONS = ("mask_fill", "etch")


def stackup_options(cfg: dict, where: str) -> dict:
    """``mask_fill`` (0 conformal to 1 filled; absent: the layered model) and ``etch`` (etch
    factor, top width ``w - 2 etch t``) from a stackup file or ``[layout]``, checked."""
    out = {}
    if cfg.get("mask_fill") is not None:
        m = cfg["mask_fill"]
        m = {"conformal": 0.0, "fill": 1.0}.get(m, m)
        try:
            m = float(m)
        except (TypeError, ValueError):
            m = -1.0
        if not 0.0 <= m <= 1.0:
            raise ValueError(f"{where}: mask_fill is conformal, fill or a fraction 0 to 1")
        out["mask_fill"] = m
    if cfg.get("etch") is not None:
        e = float(cfg["etch"])
        if not 0.0 <= e < 5.0:
            raise ValueError(f"{where}: etch is a factor >= 0 (top width w - 2 etch t)")
        out["etch"] = e
    return out


def read_stackup_options(path) -> dict:
    """The ``mask_fill`` and ``etch`` a stackup file sets at its top level."""
    import tomllib
    from pathlib import Path

    return stackup_options(tomllib.loads(Path(path).read_text()), str(path))


def read_stackup_file(path) -> list[dict]:
    """A stackup given outside the board, top first, as the PCB file's stackup entries. TOML::

        [[layer]]
        name = "F.Mask"
        type = "mask"            # copper | dielectric | mask
        t = 0.02                 # mm
        er = 3.8
        [[layer]]
        name = "F.Cu"            # copper layers by their KiCad names
        type = "copper"
        t = 0.035
        [[layer]]
        name = "core 1"
        type = "dielectric"
        t = 0.10
        er = 4.2
        tan_d = 0.015

    Before the layers the file may set ``mask_fill`` and ``etch`` (:func:`stackup_options`).
    """
    import tomllib
    from pathlib import Path

    path = Path(path)
    try:
        cfg = tomllib.loads(path.read_text())
    except OSError as e:
        raise ValueError(f"stackup file {path}: {e.strerror or e}") from None
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"stackup file {path}: {e}") from None
    extra = set(cfg) - {"layer", *STACKUP_OPTIONS}
    if extra:
        raise ValueError(f"{path}: unknown keys {sorted(extra)}; give [[layer]] tables, "
                         "mask_fill and etch")
    rows = cfg.get("layer")
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{path}: give the layers top first as [[layer]] tables")
    out = []
    for k, r in enumerate(rows, 1):
        where = f"{path}, layer {k}"
        extra = set(r) - {"name", "type", "t", "er", "tan_d"}
        if extra:
            raise ValueError(f"{where}: unknown keys {sorted(extra)}; give name, type, t, er, tan_d")
        kind = str(r.get("type", "")).lower()
        if kind not in STACKUP_KINDS or "name" not in r or "t" not in r:
            raise ValueError(f"{where}: needs name, t (mm) and type = copper, dielectric or mask")
        t = float(r["t"])
        if t <= 0:
            raise ValueError(f"{where}: t must be > 0 mm")
        d = {"name": str(r["name"]), "type": "Top Solder Mask" if kind == "mask" else kind,
             "thickness": t}
        if kind != "copper":
            d["epsilon_r"] = float(r.get("er", ER_MASK if kind == "mask" else 4.5))
            if kind == "dielectric":
                d["loss_tangent"] = float(r.get("tan_d", 0.0))
        out.append(d)
    if not any(d["type"] == "copper" for d in out):
        raise ValueError(f"{path}: no copper layer")
    return out


@dataclass
class Stackup:
    layers: list[Layer]
    note: str = ""  # where the stackup came from, when not the board file's own
    mask_fill: float | None = None  # None: mask as a layer above the copper level
    etch: float = 0.0  # etch factor: top width w - 2 etch t

    @classmethod
    def from_pcb(cls, pcb: Pcb) -> Stackup:
        out, z = [], 0.0
        rows, note = pcb.stackup, ""
        if getattr(pcb, "stackup_source", ""):
            note = f"stackup from {pcb.stackup_source}"
        elif not rows and pcb.copper:
            rows = default_stackup(pcb.copper, getattr(pcb, "thickness", None))
            note = (f"{pcb.source}: no stackup in the board file; KiCad's default is used "
                    f"({len(pcb.copper)} x {DEFAULT_CU} mm copper, FR4 er {DEFAULT_ER}, "
                    f"{getattr(pcb, 'thickness', None) or DEFAULT_THICKNESS:g} mm board). Give "
                    "the fab's with [layout] stackup = \"stackup.toml\"")
        for d in rows:
            typ = str(d.get("type", "")).lower()
            t = float(d.get("thickness", 0.0) or 0.0)
            if t <= 0:
                continue
            if typ == "copper":
                lay = Layer(d["name"], "copper", t)
            elif "mask" in typ:
                lay = Layer(d["name"], "mask", t, float(d.get("epsilon_r", ER_MASK)))
            else:
                lay = Layer(d["name"], "dielectric", t, float(d.get("epsilon_r", 4.5)),
                            float(d.get("loss_tangent", 0.0)))
            lay.z_top = z
            z += t
            out.append(lay)
        return cls(out, note, getattr(pcb, "mask_fill", None),
                   float(getattr(pcb, "etch", 0.0) or 0.0))

    def key(self) -> str:
        """What a solved cross-section depends on: a cache of them is kept per key."""
        return repr([(x.name, x.kind, x.t, x.er, x.tan_d) for x in self.layers]
                    + ([("mask_fill", self.mask_fill)] if self.mask_fill is not None else [])
                    + ([("etch", self.etch)] if self.etch else []))

    def copper(self, name: str) -> Layer:
        lay = next((x for x in self.layers if x.name == name), None)
        if lay is None:
            raise ValueError(f"copper layer {name!r} is not in the stackup (its copper: "
                             f"{', '.join(self.copper_names()) or 'none'})")
        return lay

    def copper_names(self) -> list[str]:
        return [x.name for x in self.layers if x.kind == "copper"]

    @property
    def thickness(self) -> float:
        return self.layers[-1].z_bot if self.layers else 0.0


@dataclass
class CrossSection:
    """What one segment sees: enough to build the solver geometry and to label it."""

    layer: str
    width: float  # mm
    kind: str  # microstrip | stripline | embedded | none
    plane_above: str | None
    plane_below: str | None
    gap_left: float | None  # mm from trace edge to same-layer fill, None if none
    gap_right: float | None
    coverage: float = 1.0  # fraction of sample points with the nearer plane under them

    def key(self):
        def r(v):
            return None if v is None else round(v, 3)

        return (self.layer, round(self.width, 4), self.plane_above, self.plane_below,
                r(self.gap_left), r(self.gap_right))


def _covered(pcb: Pcb, layer: str, x: float, y: float, exclude_net: str | None = None) -> bool:
    for z in pcb.zones:
        if z.layer == layer and z.net != exclude_net:
            for poly in z.polygons:
                if _in_poly(poly, x, y):
                    return True
    return False


def _ray_to_fill(pcb: Pcb, layer: str, net: str, x: float, y: float, dx: float, dy: float,
                 start: float) -> float | None:
    """Distance from (x, y) along (dx, dy) to the first fill of another net, beyond ``start``."""
    best = None
    for z in pcb.zones:
        if z.layer != layer or z.net == net:
            continue
        for poly in z.polygons:
            n = len(poly)
            for i in range(n):
                (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
                ex, ey = x2 - x1, y2 - y1
                den = dx * ey - dy * ex
                if abs(den) < 1e-12:
                    continue
                s = ((x1 - x) * ey - (y1 - y) * ex) / den  # along the ray
                u = ((x1 - x) * dy - (y1 - y) * dx) / den  # along the edge
                if 0 <= u <= 1 and s > start - 1e-9 and (best is None or s < best):
                    best = s
    return best


def cross_section(pcb: Pcb, st: Stackup, seg: Segment) -> CrossSection:
    if seg.mid is not None:
        mx, my = seg.mid
        dx, dy = seg.x2 - seg.x1, seg.y2 - seg.y1  # chord direction, good enough at the middle
    else:
        mx, my = (seg.x1 + seg.x2) / 2, (seg.y1 + seg.y2) / 2
        dx, dy = seg.x2 - seg.x1, seg.y2 - seg.y1
    n = math.hypot(dx, dy) or 1.0
    px, py = -dy / n, dx / n  # unit normal
    copper = st.copper_names()
    if seg.layer not in copper:
        raise ValueError(f"{getattr(pcb, 'source', 'board')}: a track on {seg.layer} (net "
                         f"{seg.net}), a layer the stackup does not have (its copper: "
                         f"{', '.join(copper) or 'none'})")
    i = copper.index(seg.layer)
    # sample along the segment: short pieces often have their middle over a via's antipad
    pts = [(seg.x1 + f * (seg.x2 - seg.x1), seg.y1 + f * (seg.y2 - seg.y1))
           for f in (0.5, 0.1, 0.3, 0.7, 0.9)] if seg.mid is None else [(mx, my)]

    def cover(c):
        return sum(_covered(pcb, c, x, y) for x, y in pts) / len(pts)

    above = next((c for c in reversed(copper[:i]) if cover(c) > 0), None)
    below = next((c for c in copper[i + 1:] if cover(c) > 0), None)
    coverage = max(cover(above) if above else 0.0, cover(below) if below else 0.0)
    gaps = []
    for sgn in (1, -1):
        d = _ray_to_fill(pcb, seg.layer, seg.net, mx, my, sgn * px, sgn * py, seg.width / 2)
        gaps.append(None if d is None or d - seg.width / 2 > COPLANAR_MAX else d - seg.width / 2)
    outer = i in (0, len(copper) - 1)
    if above and below:
        kind = "stripline"
    elif (above or below) and outer:
        kind = "microstrip"
    elif above or below:
        kind = "embedded"
    else:
        kind = "none"
    return CrossSection(seg.layer, seg.width, kind, above, below, gaps[0], gaps[1], coverage)


def geometry(st: Stackup, xs: CrossSection, air: float = 20.0, side: float = 10.0,
             traces: list[tuple[float, float, int | None]] | None = None) -> Geometry:
    """Solver geometry in metres (y up, y = 0 at the bottom of the board model).

    Copper between the reference planes counts only if it is the trace's own layer; a missing
    plane on one side opens the box ``air`` substrate-heights into air beyond the board surface.
    ``traces``: (centre mm, width mm, group) of the signal traces side by side (a coupled
    cluster); by default the one trace of ``xs``, centred. ``xs.width`` is their whole span.
    The stackup's ``mask_fill`` and ``etch`` shape the mask and the tracks.
    """
    lay = st.copper(xs.layer)
    zt = lay.z_top
    # vertical extent: from the plane above (or the top surface plus air) to the plane below
    top_z = st.copper(xs.plane_above).z_bot if xs.plane_above else None
    bot_z = st.copper(xs.plane_below).z_top if xs.plane_below else None
    h_ref = min(v for v in [zt - (top_z if top_z is not None else -1e9),
                            (bot_z if bot_z is not None else 1e9) - lay.z_bot]) if (
        top_z is not None or bot_z is not None) else 1.0
    z_hi = top_z if top_z is not None else -air * h_ref  # smaller z is higher
    z_lo = bot_z if bot_z is not None else st.thickness + air * h_ref

    def y(z):  # board depth (mm, down) to solver y (m, up)
        return (z_lo - z) * MM

    k = st.layers.index(lay)
    cus = [x for x in st.layers if x.kind == "copper"]
    outer = lay is cus[0] or lay is cus[-1]
    # the mask over an outer layer, and the side of the copper the substrate is on
    mask = None
    if outer:
        j = k - 1 if lay is cus[0] else k + 1
        if 0 <= j < len(st.layers) and st.layers[j].kind == "mask":
            mask = st.layers[j]
    follow = mask is not None and st.mask_fill is not None
    slabs = []
    for x in st.layers:
        a, b = max(x.z_top, z_hi), min(x.z_bot, z_lo)
        if b <= a or (follow and x is mask):
            continue
        er = x.er if x.kind in ("dielectric", "mask") else (st_dielectric_near(st, x))
        slabs.append((y(b), y(a), er))
    w = xs.width
    gaps = [g for g in (zt - top_z if top_z is not None else None,
                        bot_z - lay.z_bot if bot_z is not None else None) if g is not None]
    h_far = max(gaps) if gaps else h_ref
    half = w / 2 + side * h_far  # side walls `side` times the larger plane distance away
    # the foot of an etched track sits on the dielectric it was laminated to: an outer layer's
    # substrate, an inner layer's thicker neighbour
    if outer:
        foot_below = lay is cus[0]  # F.Cu stands on the dielectric below it
    else:
        nb = [st.layers[i] for i in (k - 1, k + 1)]
        foot_below = nb[1].t >= nb[0].t
    inset = st.etch * lay.t * MM
    ins = {"inset_top": inset} if foot_below else {"inset_bottom": inset}
    y_bot, y_top = y(lay.z_bot), y(lay.z_top)
    if traces is None:
        traces = [(0.0, w, None)]
    cond = [Rect((xc - tw / 2) * MM, y_bot, (xc + tw / 2) * MM, y_top, 1.0, g, **ins)
            for xc, tw, g in traces]
    if xs.gap_left is not None:
        cond.append(Rect(-half * MM, y_bot, -(w / 2 + xs.gap_left) * MM, y_top, 0.0, **{
            k2: v for k2, v in ins.items()}))
    if xs.gap_right is not None:
        cond.append(Rect((w / 2 + xs.gap_right) * MM, y_bot, half * MM, y_top, 0.0, **ins))
    regions = []
    if follow:
        from quirket.layout.xsection import mask_regions

        y_sub = y_bot if lay is cus[0] else y_top
        regions = mask_regions(cond, -half * MM, half * MM, y_sub, lay is cus[0], lay.t * MM,
                               mask.t * MM, mask.er, st.mask_fill)
    return Geometry(-half * MM, half * MM, 0.0, y(z_hi), slabs, cond,
                    ground_bottom=bot_z is not None, ground_top=top_z is not None,
                    regions=regions)


def st_dielectric_near(st: Stackup, cu: Layer) -> float:
    """er beside the traces at a copper layer's own level.

    Inner layers: resin from the thicker neighbouring dielectric. Outer layers: air (the solder
    mask is modelled as a layer of its own thickness above the copper level).
    """
    cus = [x for x in st.layers if x.kind == "copper"]
    if cu is cus[0] or cu is cus[-1]:
        return 1.0
    i = st.layers.index(cu)
    nb = [st.layers[j] for j in (i - 1, i + 1) if 0 <= j < len(st.layers)
          and st.layers[j].kind != "copper"]
    nb = [x for x in nb if x.kind == "dielectric"] or nb
    return max(nb, key=lambda x: x.t).er if nb else 1.0


@dataclass
class LineParams:
    """Per-metre quasi-static line parameters of one cross-section (SI units)."""

    z0: float  # ohm
    eps_eff: float
    c: float  # F/m
    l: float  # H/m
    r_dc: float  # ohm/m
    tan_d: float  # loss tangent of the dielectric nearest the trace

    @property
    def delay(self) -> float:  # s/m
        return math.sqrt(self.l * self.c)


RHO_CU = 1.72e-8  # ohm m, annealed copper at 20 C (as quirket.rf.lines)


def line_params(st: Stackup, xs: CrossSection, cache: dict | None = None) -> LineParams | None:
    """Solve one cross-section (None when there is no reference plane)."""
    if xs.kind == "none":
        return None
    key = xs.key()
    if cache is not None and key in cache:
        return cache[key]
    from quirket.layout.xsection import solve

    geo = geometry(st, xs)
    h = min(abs(c.y1 - c.y0) for c in geo.conductors[:1]) or xs.width * MM
    res = solve(geo, hmin=min(xs.width * MM, h) / 500, hmax=xs.width * MM / 4, ratio=1.15)
    lay = st.copper(xs.layer)
    out = LineParams(res.z0, res.eps_eff, res.c, res.l, RHO_CU / (xs.width * lay.t * MM * MM),
                     st_tan_d_near(st, lay))
    if cache is not None:
        cache[key] = out
    return out


def st_tan_d_near(st: Stackup, cu: Layer) -> float:
    i = st.layers.index(cu)
    nb = [st.layers[j] for j in (i - 1, i + 1) if 0 <= j < len(st.layers)
          and st.layers[j].kind == "dielectric"]
    return max(nb, key=lambda x: x.t).tan_d if nb else 0.0
