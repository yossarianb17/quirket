"""Board stackup and per-segment cross-sections (M5 stage B).

`Stackup.from_pcb` reads the KiCad stackup (copper and dielectric thicknesses, er, tan d; solder
mask thickness). `cross_section(pcb, seg)` builds the 2D geometry seen by one track segment at
its midpoint:

* reference planes: the nearest copper layer above and below whose fill (any net: ground and
  power pours both carry return current) covers the point; layers in between without fill are
  plain dielectric;
* same-layer fill beside the trace (coplanar ground), found by casting rays square to the
  segment to the nearest fill edge of another net, up to ``COPLANAR_MAX`` away;
* solder mask over an outer layer, as a uniform layer of its thickness (KiCad gives no er for
  mask here, so ``ER_MASK`` is used).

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


@dataclass
class Stackup:
    layers: list[Layer]

    @classmethod
    def from_pcb(cls, pcb: Pcb) -> Stackup:
        out, z = [], 0.0
        for d in pcb.stackup:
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
        return cls(out)

    def copper(self, name: str) -> Layer:
        return next(x for x in self.layers if x.name == name)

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
    copper = [x.name for x in st.layers if x.kind == "copper"]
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


def geometry(st: Stackup, xs: CrossSection, air: float = 20.0, side: float = 10.0) -> Geometry:
    """Solver geometry in metres (y up, y = 0 at the bottom of the board model).

    Copper between the reference planes counts only if it is the trace's own layer; a missing
    plane on one side opens the box ``air`` substrate-heights into air beyond the board surface.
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

    slabs = []
    for x in st.layers:
        a, b = max(x.z_top, z_hi), min(x.z_bot, z_lo)
        if b <= a:
            continue
        er = x.er if x.kind in ("dielectric", "mask") else (st_dielectric_near(st, x))
        slabs.append((y(b), y(a), er))
    w = xs.width
    gaps = [g for g in (zt - top_z if top_z is not None else None,
                        bot_z - lay.z_bot if bot_z is not None else None) if g is not None]
    h_far = max(gaps) if gaps else h_ref
    half = w / 2 + side * h_far  # side walls `side` times the larger plane distance away
    cond = [Rect(-w / 2 * MM, y(lay.z_bot), w / 2 * MM, y(lay.z_top), 1.0)]
    if xs.gap_left is not None:
        cond.append(Rect(-half * MM, y(lay.z_bot), -(w / 2 + xs.gap_left) * MM, y(lay.z_top),
                         0.0))
    if xs.gap_right is not None:
        cond.append(Rect((w / 2 + xs.gap_right) * MM, y(lay.z_bot), half * MM, y(lay.z_top),
                         0.0))
    return Geometry(-half * MM, half * MM, 0.0, y(z_hi), slabs, cond,
                    ground_bottom=bot_z is not None, ground_top=top_z is not None)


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
