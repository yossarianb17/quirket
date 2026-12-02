"""RF lines from a board's copper (M6 stage D).

Decision: vault/Milestones/M6-rf/Decisions/RF - board lines.md.

M5 (``quirket.layout``) owns the geometry: it reads the stackup, walks each net's copper into
sections between pads and branch points and field-solves every cross-section (Z0, eps_eff, C, L
per metre, with solder mask and coplanar fill). For transient work it turns each section into
lumped RLC cells. For RF those cells are only good well below their cutoff, and they carry no
dispersion and no frequency-dependent loss. :func:`distribute` replaces, on nets whose block pins
are all RF, the lumped cells by distributed lines, one per routed segment in order along each
section, using the same nodes, so nothing else in the circuit changes:

- :class:`SolvedLine`: the field-solved quasi-static Z0 and eps_eff of the segment's cross-section;
  for microstrip, Kirschning-Jansen dispersion of eps_eff and Z0 (the closed-form ratios applied
  to the solved values, with w / h and er of the dielectric under the strip); stripline and
  embedded lines are TEM (no dispersion). Loss: conductor (skin effect with the
  Hammerstad-Jensen current-distribution factor and optional roughness) and dielectric (loss
  tangent, with the microstrip filling factor; all of it for a buried line).
- vias (when M5 split them): series barrel R and L (frequency-independent) and the pad shunt C
  that M5 field-solved.

Not modelled here (open): bends, width steps and tees as discontinuities (the lines meet at a
node), coupled RF lines (coupled stretches stay M5's lumped coupled cells), radiation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from quirket.core.block import Block
from quirket.rf.lines import C0, ETA0, MU0, RHO_CU, Microstrip

MM = 1e-3


@dataclass
class SolvedLine:
    """A quasi-TEM line from a field-solved cross-section.

    ``z_s``, ``e0``: quasi-static Z0 (ohm) and effective permittivity from the solver. ``kind``:
    microstrip, stripline or embedded. ``w``, ``h``, ``t``: strip width, height over the nearer
    plane and copper thickness (m). ``er``, ``tan_d``: the dielectric between strip and plane.
    """

    z_s: float
    e0: float
    kind: str
    w: float
    h: float
    er: float
    t: float = 35e-6
    tan_d: float = 0.0
    rho: float = RHO_CU
    rough: float = 0.0

    def _ms(self) -> Microstrip:
        return Microstrip(self.w, self.h, self.er, self.t)

    def eps_eff(self, f):
        f = np.asarray(f, dtype=float)
        if self.kind != "microstrip" or self.er <= self.e0:
            return np.full(f.shape, self.e0)
        ms = self._ms()
        e_cf = ms.eps_eff(f)  # closed form: er - (er - e0_cf) / (1 + P)
        _, e0_cf = ms.static()
        p = (self.er - e0_cf) / np.maximum(self.er - e_cf, 1e-30) - 1.0
        return self.er - (self.er - self.e0) / (1.0 + p)

    def z0(self, f):
        f = np.asarray(f, dtype=float)
        if self.kind != "microstrip":
            return np.full(f.shape, self.z_s)
        ms = self._ms()
        ratio = ms.z0(f) / ms.z0(np.zeros(1))[0]
        return self.z_s * ratio

    def alpha_c(self, f):
        """Conductor loss, Np/m: Rs / (Z0 w) with the current-distribution and roughness
        factors (Hammerstad-Jensen; a buried strip has both faces' current, the same form)."""
        f = np.asarray(f, dtype=float)
        rs = np.sqrt(np.pi * f * MU0 * self.rho)
        k = 1.0
        if self.rough > 0:
            delta = np.sqrt(self.rho / (np.pi * np.maximum(f, 1e-30) * MU0))
            k = 1.0 + 2.0 / np.pi * np.arctan(1.4 * (self.rough / delta) ** 2)
        z = self.z0(f)
        ki = np.exp(-1.2 * (z / ETA0) ** 0.7)
        return rs / (z * self.w) * ki * k

    def alpha_d(self, f):
        """Dielectric loss, Np/m (filling factor (ef - 1) / (er - 1) er / ef for microstrip)."""
        f = np.asarray(f, dtype=float)
        ef = self.eps_eff(f)
        if self.kind == "microstrip" and self.er > 1.0:
            q = self.er / ef * (ef - 1.0) / (self.er - 1.0)
        else:
            q = 1.0
        return np.pi * f / C0 * np.sqrt(ef) * q * self.tan_d

    def gamma(self, f):
        f = np.asarray(f, dtype=float)
        beta = 2 * np.pi * f / C0 * np.sqrt(self.eps_eff(f))
        return self.alpha_c(f) + self.alpha_d(f) + 1j * beta

    def zc(self, f):
        f = np.asarray(f, dtype=float)
        beta = 2 * np.pi * np.maximum(f, 1e-3) / C0 * np.sqrt(self.eps_eff(f))
        return self.z0(f) * np.sqrt((1 - 2j * self.alpha_c(f) / beta)
                                    / (1 - 2j * self.alpha_d(f) / beta))

    def r_dc(self) -> float:
        return self.rho / (self.w * self.t) if self.t > 0 else 0.0

    def network(self, f, length, z0=50.0, name="sline"):
        from quirket.rf.lines import line_s
        from quirket.rf.network import Network

        f = np.asarray(f, dtype=float)
        return Network(f, line_s(self.zc(f), self.gamma(f) * length, z0), z0, name)


def line_for(pcb, st, seg, cache: dict | None = None) -> SolvedLine | None:
    """The :class:`SolvedLine` of a routed segment (a `quirket.layout.graph.Segment`), or None
    when it has no reference plane."""
    from quirket.layout.stackup import cross_section

    return line_from_xs(st, cross_section(pcb, st, seg), cache)


def line_from_xs(st, xs, cache: dict | None = None) -> SolvedLine | None:
    """The :class:`SolvedLine` of a `quirket.layout.stackup.CrossSection` (None: no plane)."""
    from quirket.layout.stackup import line_params

    lp = line_params(st, xs, cache)
    if lp is None:
        return None
    lay = st.copper(xs.layer)
    plane = xs.plane_below if xs.plane_below else xs.plane_above
    pl = st.copper(plane)
    h = (pl.z_top - lay.z_bot) if pl.z_top >= lay.z_bot else (lay.z_top - pl.z_bot)
    lo, hi = sorted((lay.z_bot if pl.z_top >= lay.z_bot else lay.z_top,
                     pl.z_top if pl.z_top >= lay.z_bot else pl.z_bot))
    diel = [x for x in st.layers if x.kind == "dielectric" and x.z_top < hi and x.z_bot > lo]
    tot = sum(min(x.z_bot, hi) - max(x.z_top, lo) for x in diel) or 1.0
    er = sum(x.er * (min(x.z_bot, hi) - max(x.z_top, lo)) for x in diel) / tot if diel else 4.5
    tan_d = (sum(x.tan_d * (min(x.z_bot, hi) - max(x.z_top, lo)) for x in diel) / tot
             if diel else lp.tan_d)
    return SolvedLine(lp.z0, lp.eps_eff, xs.kind, xs.width * MM, max(h, 1e-3) * MM, er,
                      lay.t * MM, tan_d)


class RFTraceNetwork(Block):
    """One net's extracted sections as distributed lines (no pins of its own).

    ``lines``: per section index, the list of (SolvedLine or None, length m) for its segments in
    order a to b; a None line (no reference plane) is a series resistor. Sections with no
    segment geometry (a via barrel) are series R and L. Coupled sections are left to M5's
    coupled cells.
    """

    def __init__(self, name: str, model, lines: dict[int, list]):
        super().__init__(name)
        self.model, self.lines = model, lines

    def nodes(self, k: int) -> list[str]:
        s = self.model.sections[k]
        n = len(self.lines.get(k, [])) or 1
        return [s.a, *(f"{self.model.net}~r{k}.{i}" for i in range(1, n)), s.b]

    def build(self, b):
        from quirket.core import elements as E

        m = self.model
        for a, c in m.ties:
            b.resistor(a, c, 1e-6)
        for node, c in m.shunts:
            b.capacitor(node, "GND", c)
        for k, s in enumerate(m.sections):
            if s.cluster is not None:
                continue
            segs = self.lines.get(k)
            if not segs:  # a via barrel (or nothing to distribute): series R and L
                if s.l > 0:
                    mid = f"{m.net}~r{k}.v"
                    b.resistor(s.a, mid, max(s.r, 1e-6))
                    b.inductor(mid, s.b, s.l)
                else:
                    b.resistor(s.a, s.b, max(s.r, 1e-6))
                continue
            nodes = self.nodes(k)
            for i, (line, length) in enumerate(segs):
                x, y = nodes[i], nodes[i + 1]
                if line is None:
                    b.resistor(x, y, max(s.r * length / max(s.length * MM, 1e-12), 1e-6))
                    continue
                b._add(E.ACLine(f"{self.name}.{k}.{i}", x, "GND", y, "GND", line, length))


def section_lines(pcb, st, model, cache: dict | None = None) -> dict[int, list]:
    """Per section, the (SolvedLine, length m) of each routed segment in order a to b."""
    from quirket.layout.graph import Segment

    out: dict[int, list] = {}
    for k, s in enumerate(model.sections):
        items = []
        for p in s.path:
            if "width_mm" not in p:  # a via barrel record
                items = []
                break
            seg = Segment(model.net, p["layer"], p["width_mm"], "a", "b", p["length_mm"],
                          p["x1"], p["y1"], p["x2"], p["y2"],
                          tuple(p["mid"]) if p.get("mid") else None)
            items.append((line_for(pcb, st, seg, cache), p["length_mm"] * MM))
        if items:
            out[k] = items
    return out


def distribute(circuit, report, pcb, st=None, cache: dict | None = None) -> list[str]:
    """Replace M5's lumped trace cells by distributed lines on every modelled net whose block
    pins are all RF. Returns the nets changed."""
    from quirket.layout.stackup import Stackup

    st = st or Stackup.from_pcb(pcb)
    cache = {} if cache is None else cache
    users: dict[str, set[str]] = {}
    nodes_of = {q: {m.net, *m.pin_nodes.values()} for q, m in report.models.items()}
    for blk in circuit.blocks.values():
        if blk.name.startswith(("trace:", "couple:", "rftrace:")):
            continue
        pins = blk.pins()
        for pname, net in blk._nets.items():
            for q, ns in nodes_of.items():
                if net in ns:
                    users.setdefault(q, set()).add(pins[pname].domain)
    done = []
    for q, m in report.models.items():
        if users.get(q) != {"rf"}:
            continue
        name = f"trace:{q}"
        if name not in circuit.blocks:
            continue
        del circuit.blocks[name]
        circuit.add(RFTraceNetwork(f"rftrace:{q}", m, section_lines(pcb, st, m, cache)))
        done.append(q)
    return done


def total_length(lines: list) -> float:
    return math.fsum(length for _l, length in lines)
