"""Primitive circuit elements and their MNA stamps.

Every block's ``build()`` turns into these primitives. The unknown vector holds the node voltages
followed by branch currents (voltage sources, inductors, transmission-line ports).

The circuit equation solved at each time point is::

    C x' + G x + f(x) = b(t)

``G``/``C`` are the static linear stamps, ``f`` the nonlinear currents (diodes), and ``b`` the
sources. Time-varying conductances (driver output stages) are restamped every step.
Every element also writes itself as SPICE so the same netlist runs in ngspice.
"""

from __future__ import annotations

import bisect
import math

import numpy as np

GROUND = {"0", "GND", "gnd"}
VT = 0.025852  # thermal voltage at 300 K


class Acc:
    """COO accumulator that drops ground (-1) rows/cols."""

    __slots__ = ("c", "r", "v")

    def __init__(self):
        self.r, self.c, self.v = [], [], []

    def add(self, i, j, val):
        if i >= 0 and j >= 0 and val != 0.0:
            self.r.append(i)
            self.c.append(j)
            self.v.append(val)

    def conductance(self, a, b, g):
        self.add(a, a, g)
        self.add(b, b, g)
        self.add(a, b, -g)
        self.add(b, a, -g)


class PWL:
    """Piecewise-linear function of time; ``corners()`` are breakpoints."""

    def __init__(self, points):
        pts = sorted((float(t), float(v)) for t, v in points)
        self.t = [p[0] for p in pts]
        self.v = [p[1] for p in pts]

    def __call__(self, t):
        if not self.t:
            return 0.0
        if t <= self.t[0]:
            return self.v[0]
        if t >= self.t[-1]:
            return self.v[-1]
        k = bisect.bisect_right(self.t, t)
        t0, t1, v0, v1 = self.t[k - 1], self.t[k], self.v[k - 1], self.v[k]
        return v0 + (v1 - v0) * (t - t0) / (t1 - t0) if t1 > t0 else v1

    def corners(self):
        return list(self.t)

    def spice(self):
        pts = list(zip(self.t, self.v))
        if not pts or pts[0][0] > 0:
            pts.insert(0, (0.0, self.v[0] if self.v else 0.0))
        return "PWL(" + " ".join(f"{t:.15g} {v:.15g}" for t, v in pts) + ")"


class Tones:
    """Sum of sines, ``sum_k a_k(t) sin(2 pi f_k t)``, each amplitude a float or a PWL of time
    (an RF generator in the transient: its carriers as waveforms). ``corners()`` are the
    amplitude breakpoints; ``max_step()`` keeps 20 steps a period of the highest carrier."""

    def __init__(self, tones):
        self.tones = [(float(f), a if isinstance(a, PWL) else float(a)) for f, a in tones]
        if not self.tones or any(f <= 0 for f, _ in self.tones):
            raise ValueError("Tones: give (frequency > 0, amplitude) pairs")

    def __call__(self, t):
        return sum((a(t) if isinstance(a, PWL) else a) * math.sin(2 * math.pi * f * t)
                   for f, a in self.tones)

    def corners(self):
        return sorted({c for _, a in self.tones if isinstance(a, PWL) for c in a.corners()})

    def max_step(self):
        return 1.0 / (20.0 * max(f for f, _ in self.tones))

    def spice(self):
        if len(self.tones) == 1 and not isinstance(self.tones[0][1], PWL):
            f, a = self.tones[0]
            return f"SIN(0 {a:.15g} {f:.15g})"
        terms = []
        for f, a in self.tones:
            if isinstance(a, PWL):
                # ngspice's pwl() extrapolates past its last point: hold the last value
                tv = [*zip(a.t, a.v), (a.t[-1] + 1e3, a.v[-1])]
                pts = ", ".join(f"{t:.15g}, {v:.15g}" for t, v in tv)
                amp = f"pwl(time, {pts})" if len(a.t) > 1 else f"{a.v[0]:.15g}"
            else:
                amp = f"{a:.15g}"
            terms.append(f"{amp}*sin({2 * math.pi * f:.15g}*time)")
        return "B:" + " + ".join(terms)


class Element:
    n_branch = 0
    nonlinear = False
    time_varying = False
    has_rhs = False
    has_history = False
    has_charge = False  # nonlinear charge storage: implements stamp_q
    ac_only = False  # frequency-domain element: AC / S-parameter analysis only, no transient
    # transient (DC) side only, even on an RF net: an RF block's own supply draw, which is not
    # part of its RF behaviour (its S-parameters already hold it)
    dc_only = False
    # Set by the transient engine: an element whose behaviour a digital event changes at run
    # time (a driver stage's command) calls ``self.notify(t_start)`` so the engine lands there.
    notify = None
    lte_branches: tuple = ()

    def __init__(self, name: str, nodes: list[str]):
        self.name = name
        self.nodes = list(nodes)
        self.ix: list[int] = []
        self.br: list[int] = []

    def bind(self, index: dict[str, int], first_branch: int):
        self.ix = [-1 if n in GROUND else index[n] for n in self.nodes]
        self.br = list(range(first_branch, first_branch + self.n_branch))

    def stamp_static(self, G: Acc, C: Acc):
        pass

    def stamp_dc(self, G: Acc):
        """Extra stamps used only for the DC operating point (default none)."""

    def stamp_tv(self, t: float, G: Acc):
        pass

    def rhs(self, t: float, b: np.ndarray):
        pass

    def rhs_dc(self, b: np.ndarray):
        self.rhs(0.0, b)

    def stamp_nl(self, x, G: Acc, f: np.ndarray, x_old=None):
        pass

    def stamp_q(self, x, Cq: Acc, q: np.ndarray):
        """Nonlinear charge: add the charge ``q`` stored at each node (current into the element
        at a node is ``dq/dt`` there) and its Jacobian ``dq/dx`` to ``Cq``. Linear capacitance
        belongs in ``stamp_static``."""

    def stamp_ac(self, w: float, Y: Acc):
        """Frequency-dependent small-signal stamps at angular frequency ``w`` (AC analysis).

        Static ``G`` and ``j w C`` are added by the engine; this adds what neither holds. The
        default is the time-varying stamp at t = 0 (driver stages at their initial state), or
        at ``t_ac`` when the analysis linearises a run at a time of it.
        """
        self.stamp_tv(getattr(self, "t_ac", 0.0), Y)

    def breakpoints(self):
        return []

    def next_breakpoint(self, t: float) -> float:
        return math.inf

    def max_step(self) -> float:
        return math.inf

    def accept(self, t: float, x: np.ndarray):
        pass

    def init_history(self, x: np.ndarray):
        pass

    def spice(self, nm) -> list[str]:
        raise NotImplementedError(f"{type(self).__name__} has no SPICE form")

    def spice_models(self) -> list[str]:
        return []


def _v(x, i):
    return x[i] if i >= 0 else 0.0


class Resistor(Element):
    def __init__(self, name, a, b, r):
        super().__init__(name, [a, b])
        if r <= 0:
            raise ValueError(f"{name}: resistance must be > 0")
        self.r = float(r)

    def stamp_static(self, G, C):
        G.conductance(self.ix[0], self.ix[1], 1.0 / self.r)

    def spice(self, nm):
        return [f"R{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {self.r:.15g}"]


class Capacitor(Element):
    def __init__(self, name, a, b, c):
        super().__init__(name, [a, b])
        self.c = float(c)

    def stamp_static(self, G, C):
        C.conductance(self.ix[0], self.ix[1], self.c)

    def spice(self, nm):
        return [f"C{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {self.c:.15g}"]


class Inductor(Element):
    n_branch = 1

    def __init__(self, name, a, b, ind):
        super().__init__(name, [a, b])
        self.l = float(ind)

    def bind(self, index, first_branch):
        super().bind(index, first_branch)
        self.lte_branches = (self.br[0],)

    def stamp_static(self, G, C):
        a, b, k = self.ix[0], self.ix[1], self.br[0]
        G.add(a, k, 1.0)
        G.add(b, k, -1.0)
        G.add(k, a, 1.0)
        G.add(k, b, -1.0)
        C.add(k, k, -self.l)

    def spice(self, nm):
        return [f"L{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {self.l:.15g}"]


class CoupledInductors(Element):
    """Inductors with mutual inductance: ``pairs[i] = (a, b)`` carries branch current i_i and
    v_a - v_b = sum_j L[i][j] di_j/dt. ``L`` is symmetric and positive definite (H).

    Exported to SPICE as one L line per inductor and a K line per coupled pair.
    """

    def __init__(self, name, pairs, L):
        L = np.asarray(L, float)
        n = len(pairs)
        if L.shape != (n, n):
            raise ValueError(f"{name}: L is {L.shape}, expected ({n}, {n})")
        if not np.allclose(L, L.T, rtol=1e-9, atol=0.0):
            raise ValueError(f"{name}: L must be symmetric")
        if np.min(np.linalg.eigvalsh(L)) <= 0:
            raise ValueError(f"{name}: L must be positive definite (|k| < 1)")
        super().__init__(name, [n_ for p in pairs for n_ in p])
        self.n_branch = n
        self.L = L

    def bind(self, index, first_branch):
        super().bind(index, first_branch)
        self.lte_branches = tuple(self.br)

    def stamp_static(self, G, C):
        for i, k in enumerate(self.br):
            a, b = self.ix[2 * i], self.ix[2 * i + 1]
            G.add(a, k, 1.0)
            G.add(b, k, -1.0)
            G.add(k, a, 1.0)
            G.add(k, b, -1.0)
            for j, kj in enumerate(self.br):
                if self.L[i, j] != 0.0:
                    C.add(k, kj, -self.L[i, j])

    def spice(self, nm):
        import re

        n = len(self.br) if self.br else self.L.shape[0]
        name = re.sub(r"[^A-Za-z0-9_]", "_", self.name)  # K lines refer to the L names
        out = [f"L{name}_{i} {nm(self.nodes[2 * i])} {nm(self.nodes[2 * i + 1])} "
               f"{self.L[i, i]:.15g}" for i in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                k = self.L[i, j] / math.sqrt(self.L[i, i] * self.L[j, j])
                if k != 0.0:
                    out.append(f"K{name}_{i}_{j} L{name}_{i} L{name}_{j} "
                               f"{k:.15g}")
        return out


class SeriesRLC(Element):
    """R, L and C in series between a and b, with no internal node: branch current i and the
    capacitor voltage u are its unknowns (v_a - v_b = R i + L di/dt + u, C du/dt = i). A
    high-Q arm (a crystal's motional branch) has internal node voltages Q times its terminal
    voltage, so a node leak there (GMIN) would load it; as branch unknowns they carry none.
    ``c`` 0 leaves the capacitor out (u held at 0)."""

    n_branch = 2

    def __init__(self, name, a, b, r, ind, c):
        super().__init__(name, [a, b])
        self.r, self.l, self.c = float(r), float(ind), float(c)

    def bind(self, index, first_branch):
        super().bind(index, first_branch)
        self.lte_branches = tuple(self.br)

    def stamp_static(self, G, C):
        a, b = self.ix
        k, ku = self.br
        G.add(a, k, 1.0)
        G.add(b, k, -1.0)
        G.add(k, a, 1.0)
        G.add(k, b, -1.0)
        G.add(k, k, -self.r)
        C.add(k, k, -self.l)
        G.add(k, ku, -1.0)
        if self.c:
            G.add(ku, k, 1.0)
            C.add(ku, ku, -self.c)
        else:
            G.add(ku, ku, 1.0)

    def spice(self, nm):
        import re

        base = re.sub(r"[^A-Za-z0-9_]", "_", self.name)
        a, b = nm(self.nodes[0]), nm(self.nodes[1])
        m1, m2 = f"{base}_m1", f"{base}_m2"
        return [f"L{base} {a} {m1} {self.l:.15g}",
                f"R{base} {m1} {m2} {self.r:.15g}",
                (f"C{base} {m2} {b} {self.c:.15g}" if self.c else f"V{base} {m2} {b} 0")]


class IdealTransformer(Element):
    """Ideal transformer: windings ``pairs[i] = (dot, end)`` with ``turns[i]``. Every winding
    has the same volts per turn, v_i / n_i = v_0 / n_0, and the ampere-turns sum to zero
    (sum n_i i_i = 0, currents into the dot ends). No magnetising current or leakage: a block
    adds those as ordinary elements. Windings are DC-isolated from each other.

    Each winding after the first carries a branch current; the first's is minus the others'
    ampere-turns. SPICE: a voltage-controlled source per winding with a current-controlled
    source back into the first.
    """

    def __init__(self, name, pairs, turns):
        if len(pairs) < 2 or len(turns) != len(pairs):
            raise ValueError(f"{name}: an ideal transformer needs two or more windings and "
                             f"one turns count each")
        if any(float(t) == 0.0 for t in turns):
            raise ValueError(f"{name}: a winding has zero turns")
        super().__init__(name, [n_ for p in pairs for n_ in p])
        self.n_branch = len(pairs) - 1
        self.turns = [float(t) for t in turns]

    def stamp_static(self, G, C):
        p0, n0 = self.ix[0], self.ix[1]
        for j, k in enumerate(self.br, start=1):
            a = self.turns[j] / self.turns[0]
            pj, nj = self.ix[2 * j], self.ix[2 * j + 1]
            G.add(pj, k, 1.0)
            G.add(nj, k, -1.0)
            G.add(p0, k, -a)
            G.add(n0, k, a)
            G.add(k, pj, 1.0)
            G.add(k, nj, -1.0)
            G.add(k, p0, -a)
            G.add(k, n0, a)

    def spice(self, nm):
        import re

        base = re.sub(r"[^A-Za-z0-9_]", "_", self.name)
        p0, n0 = nm(self.nodes[0]), nm(self.nodes[1])
        out = []
        for j in range(1, len(self.turns)):
            a = self.turns[j] / self.turns[0]
            pj, nj = nm(self.nodes[2 * j]), nm(self.nodes[2 * j + 1])
            mid = f"{base}_m{j}"
            out += [f"E{base}_{j} {pj} {mid} {p0} {n0} {a:.15g}",
                    f"V{base}_{j} {mid} {nj} 0",
                    f"F{base}_{j} {p0} {n0} V{base}_{j} {-a:.15g}"]
        return out


class VSource(Element):
    """Voltage source p-n; value is a float, a PWL, or a callable of t."""

    n_branch = 1
    has_rhs = True

    def __init__(self, name, p, n, value):
        super().__init__(name, [p, n])
        self.value = value

    def v(self, t):
        val = self.value
        return val(t) if callable(val) else float(val)

    def stamp_static(self, G, C):
        a, b, k = self.ix[0], self.ix[1], self.br[0]
        G.add(a, k, 1.0)
        G.add(b, k, -1.0)
        G.add(k, a, 1.0)
        G.add(k, b, -1.0)

    def rhs(self, t, b):
        b[self.br[0]] += self.v(t)

    def breakpoints(self):
        return self.value.corners() if isinstance(self.value, (PWL, Tones)) else []

    def max_step(self):
        return self.value.max_step() if isinstance(self.value, Tones) else math.inf

    def spice(self, nm):
        val = self.value
        src = val.spice() if isinstance(val, (PWL, Tones)) else f"DC {float(val):.15g}"
        p, n = nm(self.nodes[0]), nm(self.nodes[1])
        if src.startswith("B:"):  # a behavioural source (amplitude envelopes)
            return [f"B{self.name} {p} {n} V={src[2:]}"]
        return [f"V{self.name} {p} {n} {src}"]


class ISource(Element):
    """Current ``value`` flows from p through the source to n (out of node p)."""

    has_rhs = True

    def __init__(self, name, p, n, value):
        super().__init__(name, [p, n])
        self.value = value

    def i(self, t):
        val = self.value
        return val(t) if callable(val) else float(val)

    def rhs(self, t, b):
        i = self.i(t)
        if self.ix[0] >= 0:
            b[self.ix[0]] -= i
        if self.ix[1] >= 0:
            b[self.ix[1]] += i

    def breakpoints(self):
        return self.value.corners() if isinstance(self.value, PWL) else []

    def spice(self, nm):
        val = self.value
        src = val.spice() if isinstance(val, PWL) else f"DC {float(val):.15g}"
        return [f"I{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {src}"]


class Regulator(Element):
    """Series linear regulator: ``out`` - ``gnd`` = min(vnom, max(0, in - gnd - v_drop)) less
    ``r_out`` times the output current, which is drawn from ``in``; ``i_q`` flows from ``in`` to
    ``gnd`` as well (ground current). Piecewise linear: regulating, in dropout, or off."""

    nonlinear = True
    n_branch = 1

    def __init__(self, name, vin, out, gnd, vnom, v_drop, r_out=0.0, i_q=0.0, en=None,
                 v_on=None, v_off=None, i_limit=None):
        super().__init__(name, [vin, out, gnd] + ([en] if en is not None else []))
        self.vnom, self.v_drop = float(vnom), float(v_drop)
        self.r_out, self.i_q = float(r_out), float(i_q)
        self.region = "regulating"
        # enable input (optional): on above v_on, off below v_off (hysteresis), the state kept
        # from the last accepted time step; off is a high-impedance output and no i_q
        self.has_en = en is not None
        self.v_on = float(v_on) if v_on is not None else None
        self.v_off = float(v_off) if v_off is not None else self.v_on
        self.enabled = False
        self.has_history = self.has_en
        # current limit (optional): the output current is held at i_limit, the voltage drops
        self.i_limit = float(i_limit) if i_limit else None

    def _en(self, x) -> bool:
        v = _v(x, self.ix[3]) - _v(x, self.ix[2])
        return v > (self.v_off if self.enabled else self.v_on)

    def _limited(self, x) -> bool:
        """Over the limit: the output asks for more than ``i_limit``, or, while limited, the
        output still sits below the voltage it would regulate to at the limit."""
        i_n, o, g = self.ix[:3]
        if x[self.br[0]] > self.i_limit * (1 + 1e-9):
            return True
        if self.region != "limited":
            return False
        head = _v(x, i_n) - _v(x, g) - self.v_drop
        v_set = min(self.vnom, max(head, 0.0)) - self.r_out * self.i_limit
        return _v(x, o) - _v(x, g) < v_set - 1e-9

    def init_history(self, x):
        if self.has_en:
            self.enabled = self._en(x)

    def accept(self, t, x):
        if self.has_en:
            self.enabled = self._en(x)

    def stamp_nl(self, x, G, f, x_old=None):
        i_n, o, g = self.ix[:3]
        k = self.br[0]
        if self.has_en and not self._en(x):
            self.region = "disabled"
            G.add(i_n, k, 1.0)
            G.add(o, k, -1.0)
            G.add(k, k, 1.0)  # branch row: i = 0
            return
        if self.i_limit is not None and self._limited(x):
            self.region = "limited"
            G.add(i_n, k, 1.0)
            G.add(o, k, -1.0)
            if i_n >= 0:
                f[i_n] += self.i_q
            if g >= 0:
                f[g] -= self.i_q
            G.add(k, k, 1.0)  # branch row: i = i_limit
            f[k] -= self.i_limit
            return
        head = _v(x, i_n) - _v(x, g) - self.v_drop
        self.region = ("regulating" if head >= self.vnom else "dropout" if head > 0
                       else "off")
        # KCL: the branch current k flows from ``in`` into ``out``; i_q from ``in`` to ``gnd``
        G.add(i_n, k, 1.0)
        G.add(o, k, -1.0)
        if i_n >= 0:
            f[i_n] += self.i_q
        if g >= 0:
            f[g] -= self.i_q
        # branch row: v(out) - v(gnd) + r_out i = v_set
        G.add(k, o, 1.0)
        G.add(k, g, -1.0)
        G.add(k, k, self.r_out)
        if self.region == "regulating":
            f[k] -= self.vnom
        elif self.region == "dropout":
            G.add(k, i_n, -1.0)
            G.add(k, g, 1.0)
            f[k] += self.v_drop

    def spice(self, nm):
        if self.has_en or self.i_limit is not None:
            raise NotImplementedError(f"{self.name}: a regulator's enable and current limit "
                                      "have no SPICE form yet")
        i_n, o, g = (nm(n) for n in self.nodes)
        a, b = nm(self.name + "_set"), nm(self.name + "_sense")
        return [f"B{self.name} {a} {g} V=min({self.vnom:.15g}, max(0, V({i_n},{g})-{self.v_drop:.15g}))",
                f"V{self.name}_s {a} {b} 0",
                f"R{self.name}_o {b} {o} {max(self.r_out, 1e-6):.15g}",
                f"F{self.name} {i_n} {g} V{nm(self.name)}_s 1",
                f"I{self.name}_q {i_n} {g} DC {self.i_q:.15g}"]


def pnjlim(vnew, vold, vt, vcrit):
    """SPICE junction voltage limiting."""
    if vnew > vcrit and abs(vnew - vold) > 2 * vt:
        if vold > 0:
            arg = 1 + (vnew - vold) / vt
            vnew = vold + vt * math.log(arg) if arg > 0 else vcrit
        else:
            vnew = vt * math.log(vnew / vt)
    return vnew


class Diode(Element):
    """Shockley diode with constant junction capacitance (SPICE level 1, rs = 0)."""

    nonlinear = True

    def __init__(self, name, a, k, i_s=1e-14, n=1.0, cj=0.0):
        super().__init__(name, [a, k])
        self.i_s, self.n, self.cj = float(i_s), float(n), float(cj)
        self.nvt = self.n * VT
        self.vcrit = self.nvt * math.log(self.nvt / (math.sqrt(2) * self.i_s))
        self.vd = 0.0

    def stamp_static(self, G, C):
        if self.cj:
            C.conductance(self.ix[0], self.ix[1], self.cj)

    def stamp_nl(self, x, G, f, x_old=None):
        a, k = self.ix
        v_raw = _v(x, a) - _v(x, k)
        vd = pnjlim(v_raw, self.vd, self.nvt, self.vcrit)
        # Newton has not converged while the junction voltage is being limited (SPICE "noncon").
        self.limited = abs(vd - v_raw) > 1e-9 + 1e-6 * abs(v_raw)
        self.vd = vd
        e = math.exp(min(vd / self.nvt, 200.0))
        i = self.i_s * (e - 1.0)
        g = self.i_s * e / self.nvt + 1e-12
        i += 1e-12 * vd
        # linearised current about vd: i(v) ~ i + g (v - vd) -> Norton equivalent
        ieq = i - g * vd
        G.conductance(a, k, g)
        if a >= 0:
            f[a] += ieq
        if k >= 0:
            f[k] -= ieq

    def _model(self):
        return "D_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)

    def spice(self, nm):
        return [f"D{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {self._model()}"]

    def spice_models(self):
        return [f".model {self._model()} D(IS={self.i_s:.6g} N={self.n:.6g} CJO={self.cj:.6g})"]


class SwitchedStage(Element):
    """CMOS push-pull output stage: out to hi through r_up/s(t), out to lo through r_dn/(1-s(t)).

    ``s(t)`` is a piecewise-linear control (0 = low, 1 = high) built at run time from the digital
    input. Supply current really flows through the ``hi``/``lo`` pins. In SPICE it is two B
    sources controlled by a PWL voltage on an auxiliary node.
    """

    time_varying = True

    def __init__(self, name, hi, out, lo, r_up, r_dn, t_ramp, s0=0.0):
        super().__init__(name, [hi, out, lo])
        self.g_up, self.g_dn = 1.0 / r_up, 1.0 / r_dn
        self.t_ramp = float(t_ramp)
        self.s = PWL([(0.0, s0)])
        self.e: PWL | None = None  # output enable e(t), 0 = high impedance; None = always on
        self.started = False

    def enable_control(self, e0: float = 1.0):
        """Give the stage an output enable: both conductances scale with e(t) (0 = off)."""
        self.e = PWL([(0.0, float(e0))])

    def _ramp(self, attr: str, level: float, t_start: float):
        level = float(level)
        if not self.started:
            setattr(self, attr, PWL([(0.0, level)]))
            return
        if self.notify is not None:
            self.notify(t_start)
        pw = getattr(self, attr)
        s_now = pw(t_start)
        k = bisect.bisect_right(pw.t, t_start)
        del pw.t[k:]
        del pw.v[k:]
        if pw.t[-1] < t_start:
            pw.t.append(t_start)
            pw.v.append(s_now)
        dur = self.t_ramp * abs(level - s_now)
        if dur > 0:
            pw.t.append(t_start + dur)
            pw.v.append(level)

    def command(self, level: float, t_start: float):
        """Ramp s(t) to ``level`` starting at ``t_start``; mid-ramp commands start from now."""
        self._ramp("s", level, t_start)

    def enable(self, level: float, t_start: float):
        """Ramp the enable e(t) to ``level`` (1 on, 0 high impedance) from ``t_start``."""
        if self.e is None:
            self.enable_control(1.0)
        self._ramp("e", level, t_start)

    def stamp_tv(self, t, G):
        s = self.s(t)
        e = 1.0 if self.e is None else self.e(t)
        hi, out, lo = self.ix
        G.conductance(hi, out, self.g_up * s * e)
        G.conductance(out, lo, self.g_dn * (1.0 - s) * e)

    def next_breakpoint(self, t):
        tq = t * (1 + 1e-12) + 1e-21
        tn = math.inf
        for pw in (self.s, self.e):
            if pw is None:
                continue
            k = bisect.bisect_right(pw.t, tq)
            if k < len(pw.t):
                tn = min(tn, pw.t[k])
        return tn

    def spice(self, nm):
        hi, out, lo = (nm(n) for n in self.nodes)
        base = "".join(ch if ch.isalnum() else "_" for ch in self.name)
        ctl = "s_" + base
        lines = [f"V{self.name}_s {ctl} 0 {self.s.spice()}"]
        en = ""
        if self.e is not None:
            lines.append(f"V{self.name}_e e_{base} 0 {self.e.spice()}")
            en = f"*V(e_{base})"
        return lines + [
            f"B{self.name}_up {hi} {out} I=V({hi},{out})*V({ctl}){en}*{self.g_up:.15g}",
            f"B{self.name}_dn {out} {lo} I=V({out},{lo})*(1-V({ctl})){en}*{self.g_dn:.15g}",
        ]


class IVTable:
    """A tabulated current ``i(v)``: linear between rows, extended linearly past both ends with
    the end segments' slopes. ``(i, di/dv) = table(v)``."""

    def __init__(self, v, i):
        self.v = np.asarray(v, dtype=float)
        self.i = np.asarray(i, dtype=float)
        if self.v.size == 1:
            self.v = np.array([self.v[0], self.v[0] + 1.0])
            self.i = np.array([self.i[0], self.i[0]])
        self.slope = np.diff(self.i) / np.diff(self.v)

    def __call__(self, v: float) -> tuple[float, float]:
        k = int(np.searchsorted(self.v, v, side="right")) - 1
        k = min(max(k, 0), self.slope.size - 1)
        g = float(self.slope[k])
        return float(self.i[k] + g * (v - self.v[k])), g

    def spice(self, arg: str) -> str:
        pts = ", ".join(f"{a:.9g}, {b:.9g}" for a, b in zip(self.v, self.i, strict=True))
        return f"pwl({arg}, {pts})"


class IVLoad(Element):
    """Two-terminal load whose current ``a -> k`` is a tabulated function of ``V(a, k)``
    (:class:`IVTable`: linear between rows, end slopes carried on). A supply draw that is not
    a plain resistor: a data sheet's current at its operating voltage with its slope. In SPICE:
    a B source with ``pwl()`` of the branch voltage."""

    nonlinear = True

    def __init__(self, name, a, k, table: IVTable):
        super().__init__(name, [a, k])
        self.table = table

    def stamp_nl(self, x, G, f, x_old=None):
        a, k = self.ix
        v = _v(x, a) - _v(x, k)
        i, g = self.table(v)
        g += 1e-12
        ieq = i - g * v
        G.conductance(a, k, g)
        if a >= 0:
            f[a] += ieq
        if k >= 0:
            f[k] -= ieq

    def spice(self, nm):
        a, k = (nm(n) for n in self.nodes)
        return [f"B{self.name} {a} {k} I={self.table.spice(f'V({a},{k})')}"]


class TableStage(SwitchedStage):
    """Behavioural I/O buffer from I-V tables (IBIS): between ``hi`` (pull-up reference),
    ``out`` (the pad) and ``lo`` (pull-down reference), the current into the pad is::

        ku(t) Ipu(V_hi - V_out) + kd(t) Ipd(V_out - V_lo) + Ipc(V_hi - V_out) + Igc(V_out - V_lo)

    with ``ku = s e`` and ``kd = (1 - s) e``: ``s(t)`` the switching control a digital input
    ramps over ``t_ramp`` (as :class:`SwitchedStage`), ``e(t)`` the output enable. The clamp
    tables always conduct; a missing table is no current. Currents are into the pad, the IBIS
    sign. In SPICE: B sources with ``pwl()`` of the pad voltage, scaled by the control node.
    """

    nonlinear = True
    has_rhs = True  # rhs(t) is the first call of every solve: it records the solve's time

    def __init__(self, name, hi, out, lo, pullup=None, pulldown=None, power_clamp=None,
                 gnd_clamp=None, t_ramp=1e-9, s0=0.0):
        Element.__init__(self, name, [hi, out, lo])
        self.pu, self.pd, self.pc, self.gc = pullup, pulldown, power_clamp, gnd_clamp
        self.t_ramp = self.t_rise = float(t_ramp)
        self.s = PWL([(0.0, s0)])
        self.e = None
        self.started = False
        self._t = 0.0

    t_fall = None  # falling-edge ramp time; None: t_ramp both ways

    def command(self, level: float, t_start: float):
        """Ramp s(t) to ``level`` from ``t_start``: over ``t_ramp`` rising, ``t_fall`` falling."""
        rise = float(level) >= self.s(t_start)
        self.t_ramp = self.t_rise if rise or self.t_fall is None else self.t_fall
        self._ramp("s", level, t_start)

    def rhs(self, t, b):
        self._t = t

    def rhs_dc(self, b):
        self._t = 0.0

    def stamp_tv(self, t, G):
        pass

    def currents(self, v_hi, v_out, v_lo, t):
        """(current pad -> lo, d/dV_out-V_lo, current pad -> hi, d/dV_out-V_hi) at time t."""
        s = self.s(t)
        e = 1.0 if self.e is None else self.e(t)
        u, d = v_hi - v_out, v_out - v_lo
        i_lo = g_lo = i_hi = g_hi = 0.0
        for tab, k in ((self.pd, (1.0 - s) * e), (self.gc, 1.0)):
            if tab is not None and k:
                i, g = tab(d)
                i_lo += k * i
                g_lo += k * g
        for tab, k in ((self.pu, s * e), (self.pc, 1.0)):
            if tab is not None and k:
                i, g = tab(u)
                i_hi += k * i
                g_hi -= k * g  # d/d(V_out - V_hi) of i(V_hi - V_out)
        return i_lo, g_lo, i_hi, g_hi

    def stamp_nl(self, x, G, f, x_old=None):
        hi, out, lo = self.ix
        v_hi, v_out, v_lo = _v(x, hi), _v(x, out), _v(x, lo)
        i_lo, g_lo, i_hi, g_hi = self.currents(v_hi, v_out, v_lo, self._t)
        for other, i, g, v in ((lo, i_lo, g_lo, v_out - v_lo), (hi, i_hi, g_hi, v_out - v_hi)):
            g += 1e-12
            ieq = i - g * v
            G.conductance(out, other, g)
            if out >= 0:
                f[out] += ieq
            if other >= 0:
                f[other] -= ieq

    def spice(self, nm):
        hi, out, lo = (nm(n) for n in self.nodes)
        base = "".join(ch if ch.isalnum() else "_" for ch in self.name)
        ctl = "s_" + base
        lines = [f"V{self.name}_s {ctl} 0 {self.s.spice()}"]
        en = ""
        if self.e is not None:
            lines.append(f"V{self.name}_e e_{base} 0 {self.e.spice()}")
            en = f"*V(e_{base})"
        u, d = f"V({hi},{out})", f"V({out},{lo})"
        if self.pd is not None:
            lines.append(f"B{self.name}_pd {out} {lo} I=(1-V({ctl})){en}*{self.pd.spice(d)}")
        if self.gc is not None:
            lines.append(f"B{self.name}_gc {out} {lo} I={self.gc.spice(d)}")
        if self.pu is not None:
            lines.append(f"B{self.name}_pu {out} {hi} I=V({ctl}){en}*{self.pu.spice(u)}")
        if self.pc is not None:
            lines.append(f"B{self.name}_pc {out} {hi} I={self.pc.spice(u)}")
        return lines


class Switch(SwitchedStage):
    """Analog switch between ``a`` and ``b``: conductance g_off + (g_on - g_off) s(t), with s(t)
    the piecewise-linear control (0 open, 1 closed) a digital input sets through
    :meth:`command` (a FET pass gate or a relay). In SPICE, one B source controlled by a PWL."""

    def __init__(self, name, a, b, r_on, r_off, t_ramp, s0=0.0):
        Element.__init__(self, name, [a, b])
        self.g_on, self.g_off = 1.0 / r_on, (1.0 / r_off if r_off else 0.0)
        self.t_ramp = float(t_ramp)
        self.s = PWL([(0.0, s0)])
        self.e = None
        self.started = False

    def stamp_tv(self, t, G):
        a, b = self.ix
        G.conductance(a, b, self.g_off + (self.g_on - self.g_off) * self.s(t))

    def spice(self, nm):
        a, b = (nm(n) for n in self.nodes)
        ctl = "s_" + "".join(ch if ch.isalnum() else "_" for ch in self.name)
        return [f"V{self.name}_s {ctl} 0 {self.s.spice()}",
                (f"B{self.name} {a} {b} I=V({a},{b})*({self.g_off:.15g}+"
                f"{self.g_on - self.g_off:.15g}*V({ctl}))")]


class Amplifier(Element):
    """Voltage amplifier: ``out`` = ``ref`` + gain (``inp`` - ``inn``), through a single pole at
    ``f_pole`` (none if 0) and an output resistance ``r_out``; with supply nodes ``hi``/``lo`` the
    output is held within [v(lo) + swing_lo, v(hi) - swing_hi]. Inputs draw no current. The
    output current returns through ``lo`` (ground without supplies); ``i_q`` flows from ``hi``
    to ``lo``. Piecewise linear: linear, or clamped at either rail.

    The pole is an internal node ``x``: x + tau dx/dt = ref + gain (inp - inn)."""

    nonlinear = True
    n_branch = 1

    def __init__(self, name, inp, inn, ref, out, gain, f_pole=0.0, r_out=0.0, hi=None,
                 lo=None, swing_hi=0.0, swing_lo=0.0, i_q=0.0, x=None):
        self.clamped = hi is not None and lo is not None
        self.has_pole = bool(f_pole)
        nodes = [inp, inn, ref, out, hi or "0", lo or "0", x or "0"]
        super().__init__(name, nodes)
        self.gain, self.f_pole, self.r_out = float(gain), float(f_pole), float(r_out)
        self.swing_hi, self.swing_lo, self.i_q = float(swing_hi), float(swing_lo), float(i_q)
        self.region = "linear"

    def stamp_static(self, G, C):
        p, n, r, _o, _hi, _lo, x = self.ix
        if self.has_pole:  # node x: (x - ref - gain (p - n)) + tau dx/dt = 0, scaled 1 S
            G.add(x, x, 1.0)
            G.add(x, r, -1.0)
            G.add(x, p, -self.gain)
            G.add(x, n, self.gain)
            C.add(x, x, 1.0 / (2 * math.pi * self.f_pole))

    def _target(self, x):
        p, n, r, _o, _hi, _lo, xi = self.ix
        if self.has_pole:
            return _v(x, xi)
        return _v(x, r) + self.gain * (_v(x, p) - _v(x, n))

    def stamp_nl(self, x, G, f, x_old=None):
        p, n, r, o, hi, lo, xi = self.ix
        k = self.br[0]
        # KCL: branch current k flows out of the amplifier into ``out``, from ``lo``
        G.add(o, k, -1.0)
        G.add(lo, k, 1.0)
        if self.i_q:
            if hi >= 0:
                f[hi] += self.i_q
            if lo >= 0:
                f[lo] -= self.i_q
        # branch row: v(out) - r_out i = target (current out of the amp lowers v(out))
        G.add(k, o, 1.0)
        G.add(k, k, self.r_out)
        tgt = self._target(x)
        top = _v(x, hi) - self.swing_hi
        bot = _v(x, lo) + self.swing_lo
        # Regions change one step at a time (low <-> linear <-> high): inside a feedback loop a
        # clamped output opens the loop, so the next iterate's target lands far past the other
        # rail; going through the linear region first lets Newton close the loop again.
        want = ("high" if tgt > top else "low" if tgt < bot else "linear") if self.clamped \
            else "linear"
        if self.clamped and top < bot:
            # supply below the two swings (an unpowered part): no range to clamp into, so the
            # output sits midway; choosing high or low here would flip every iteration
            want = "dead"
        elif {want, self.region} == {"high", "low"}:
            want = "linear"
        self.region = want
        if want == "dead":
            G.add(k, hi, -0.5)
            G.add(k, lo, -0.5)
            f[k] += 0.5 * (self.swing_hi - self.swing_lo)
        elif want == "high":
            G.add(k, hi, -1.0)
            f[k] += self.swing_hi
        elif want == "low":
            G.add(k, lo, -1.0)
            f[k] -= self.swing_lo
        else:
            if self.has_pole:
                G.add(k, xi, -1.0)
            else:
                G.add(k, r, -1.0)
                G.add(k, p, -self.gain)
                G.add(k, n, self.gain)

    def stamp_ac(self, w, Y):
        """Nothing: AC linearises :meth:`stamp_nl` at the operating point (clamps included)."""

    def spice(self, nm):
        p, n, r, o, hi, lo, xi = (nm(v) for v in self.nodes)
        base = "".join(ch if ch.isalnum() else "_" for ch in self.name)
        lines = []
        if self.has_pole:
            tgt = f"V({xi})"
            lines += [f"B{self.name}_x 0 {xi} I=V({r})+{self.gain:.15g}*(V({p})-V({n}))",
                      f"R{self.name}_x {xi} 0 1",
                      f"C{self.name}_x {xi} 0 {1.0 / (2 * math.pi * self.f_pole):.15g}"]
        else:
            tgt = f"(V({r})+{self.gain:.15g}*(V({p})-V({n})))"
        if self.clamped:
            tgt = (f"min(max({tgt}, V({lo})+{self.swing_lo:.15g}), "
                   f"V({hi})-{self.swing_hi:.15g})")
        a = "o_" + base
        lines += [f"B{self.name} {a} {lo} V={tgt}-V({lo})",
                  f"V{self.name}_s {a} {a}_s 0",
                  f"R{self.name}_o {a}_s {o} {max(self.r_out, 1e-6):.15g}"]
        if self.i_q:
            lines.append(f"I{self.name}_q {hi} {lo} DC {self.i_q:.15g}")
        return lines


class TLine(Element):
    """Lossless two-port transmission line, method of characteristics (Branin).

    Port 1 is (p1, n1), port 2 is (p2, n2). Branch currents flow into the line at p1 and p2.
    The step is limited to the delay, so the history term is always known.
    """

    n_branch = 2
    has_rhs = True
    has_history = True

    def __init__(self, name, p1, n1, p2, n2, z0, td):
        super().__init__(name, [p1, n1, p2, n2])
        self.z0, self.td = float(z0), float(td)
        self.h_t: list[float] = []
        self.h_e1: list[float] = []  # v2 + z0 i2, seen at port 1 after td
        self.h_e2: list[float] = []  # v1 + z0 i1, seen at port 2 after td
        self.dc = False

    def stamp_static(self, G, C):
        p1, n1, p2, n2 = self.ix
        k1, k2 = self.br
        for node, sign, k in ((p1, 1, k1), (n1, -1, k1), (p2, 1, k2), (n2, -1, k2)):
            G.add(node, k, sign)
            G.add(k, node, sign)
        # transient rows: v_port - z0 i = E(t); DC rows are replaced in stamp_dc
        self._static_z = True

    def stamp_tv(self, t, G):
        k1, k2 = self.br
        if self.dc:
            # DC: v1 - v2 = 0 and i1 + i2 = 0 (row k1: v1 - v2; row k2: i1 + i2)
            _p1, _n1, p2, n2 = self.ix
            G.add(k1, p2, -1.0)
            G.add(k1, n2, 1.0)
            # row k2 currently holds v2; cancel it and write i1 + i2
            G.add(k2, p2, -1.0)
            G.add(k2, n2, 1.0)
            G.add(k2, k1, 1.0)
            G.add(k2, k2, 1.0)
        else:
            G.add(k1, k1, -self.z0)
            G.add(k2, k2, -self.z0)

    time_varying = True

    def _interp(self, arr, t):
        ts = self.h_t
        if t <= ts[0]:
            return arr[0]
        k = bisect.bisect_right(ts, t)
        if k >= len(ts):
            return arr[-1]
        t0, t1 = ts[k - 1], ts[k]
        lin = arr[k - 1] + (arr[k] - arr[k - 1]) * (t - t0) / (t1 - t0)
        if k < 2 or not self.quadratic:
            return lin
        # second order through the point before: in a long chain of short lines (a lossy
        # line's cells) linear interpolation of the history is the largest error; off for a
        # single line, where it would overshoot at a sharp edge
        t_, a_ = ts[k - 2], arr[k - 2]
        if t0 - t_ <= 0:
            return lin
        d1 = (arr[k] - arr[k - 1]) / (t1 - t0)
        d0 = (arr[k - 1] - a_) / (t0 - t_)
        return lin + (d1 - d0) / (t1 - t_) * (t - t0) * (t - t1)

    quadratic = False

    def rhs(self, t, b):
        if self.dc:
            return
        k1, k2 = self.br
        b[k1] += self._interp(self.h_e1, t - self.td)
        b[k2] += self._interp(self.h_e2, t - self.td)

    def _ports(self, x):
        p1, n1, p2, n2 = self.ix
        k1, k2 = self.br
        v1 = _v(x, p1) - _v(x, n1)
        v2 = _v(x, p2) - _v(x, n2)
        return v1, x[k1], v2, x[k2]

    def init_history(self, x):
        v1, i1, v2, i2 = self._ports(x)
        self.h_t = [-self.td, 0.0]
        e1, e2 = v2 + self.z0 * i2, v1 + self.z0 * i1
        self.h_e1 = [e1, e1]
        self.h_e2 = [e2, e2]

    # Breakpoint propagation (off by default): a corner in the wave entering one port (a
    # source's edge) lands a step where it arrives, so the arriving edge is resolved however
    # long the line's own step limit is. ``propagate``: False, True (arrival ``td`` later at
    # the other port), or (delay for a wave entering port 1, delay for one entering port 2),
    # None for a direction not followed (a chain of cells follows its whole length).
    propagate = False
    CORNER_TOL = 1e-5  # V: slope change times step that counts as a corner

    def _corner(self):
        ts = self.h_t
        if len(ts) < 3:
            return
        t0, t1, t2 = ts[-3], ts[-2], ts[-1]
        if t1 - t0 <= 0 or t2 - t1 <= 0:
            return
        d1, d2 = (self.td, self.td) if self.propagate is True else self.propagate
        # h_e2 holds the wave entering at port 1, h_e1 the one entering at port 2
        for arr, d in ((self.h_e2, d1), (self.h_e1, d2)):
            if d is None:
                continue
            s0 = (arr[-2] - arr[-3]) / (t1 - t0)
            s1 = (arr[-1] - arr[-2]) / (t2 - t1)
            if abs(s1 - s0) * min(t1 - t0, t2 - t1) > self.CORNER_TOL:
                bps = self.__dict__.setdefault("_bps", [])
                bisect.insort(bps, t1 + d)

    def next_breakpoint(self, t: float) -> float:
        bps = self.__dict__.get("_bps")
        if not bps:
            return math.inf
        k = bisect.bisect_right(bps, t)
        if k > 64:
            del bps[:k]
            k = 0
        return bps[k] if k < len(bps) else math.inf

    def accept(self, t, x):
        v1, i1, v2, i2 = self._ports(x)
        if t <= self.h_t[-1]:
            return
        self.h_t.append(t)
        self.h_e1.append(v2 + self.z0 * i2)
        self.h_e2.append(v1 + self.z0 * i1)
        if self.propagate:
            self._corner()
        if len(self.h_t) > 4096:
            cut = bisect.bisect_left(self.h_t, t - 2 * self.td) - 2
            if cut > 0:
                del self.h_t[:cut], self.h_e1[:cut], self.h_e2[:cut]

    def max_step(self):
        return self.td

    def _ac_line(self, w):
        """(characteristic impedance, exp(-gamma l)) at angular frequency ``w``."""
        return self.z0, np.exp(-1j * w * self.td)

    def stamp_ac(self, w, Y):
        # Rows k1, k2 already hold v1 and v2 (static stamp). Characteristic equations:
        #   v1 - Zc i1 = D (v2 + Zc i2),  v2 - Zc i2 = D (v1 + Zc i1),  D = exp(-gamma l).
        # Finite at every frequency, unlike the Z or Y matrix of a lossless line.
        zc, d = self._ac_line(w)
        p1, n1, p2, n2 = self.ix
        k1, k2 = self.br
        Y.add(k1, k1, -zc)
        Y.add(k1, p2, -d)
        Y.add(k1, n2, d)
        Y.add(k1, k2, -d * zc)
        Y.add(k2, k2, -zc)
        Y.add(k2, p1, -d)
        Y.add(k2, n1, d)
        Y.add(k2, k1, -d * zc)

    def spice(self, nm):
        n = [nm(v) for v in self.nodes]
        return [f"T{self.name} {n[0]} {n[1]} {n[2]} {n[3]} Z0={self.z0:.15g} TD={self.td:.15g}"]


class ACLine(TLine):
    """Two-port line given by ``zc(f)`` and ``gamma(f)`` per metre (lossy, dispersive).

    Frequency domain only (``ac_only``). At DC it is the series resistance ``r_dc`` (ohm) with no
    shunt path, so a bias network through the line has the right operating point.
    """

    ac_only = True

    def __init__(self, name, p1, n1, p2, n2, model, length):
        super().__init__(name, p1, n1, p2, n2, 50.0, 1e-12)
        self.model, self.length = model, float(length)

    def stamp_tv(self, t, G):
        if self.dc:
            super().stamp_tv(t, G)
            G.add(self.br[0], self.br[0], -self.model.r_dc() * self.length)

    def _ac_line(self, w):
        f = max(w, 1e-3) / (2 * np.pi)
        if hasattr(self.model, "at"):  # memoised per frequency (quirket.rf.board.SolvedLine)
            zc, g = self.model.at(f)
            return zc, np.exp(-g * self.length)
        f = np.array([f])
        zc = complex(self.model.zc(f)[0])
        gl = complex(self.model.gamma(f)[0]) * self.length
        return zc, np.exp(-gl)

    def transient_form(self, f_max: float | None = None) -> list[Element]:
        """The passive network that stands in for this line in a transient (see
        :mod:`quirket.core.lossyline`), fitted up to ``f_max`` (default
        ``lossyline.F_MAX``). Internal nodes are named ``{name}~k``."""
        from quirket.core import lossyline

        f_max = float(f_max or lossyline.F_MAX)
        p1, n1, p2, n2 = self.nodes
        els = lossyline.elements(self.name, p1, n1, p2, n2, self.model, self.length, f_max,
                                 fit_=lossyline.cached_fit(self.model, f_max))
        for e in els:
            e.block = getattr(self, "block", None)
        return els

    def spice(self, nm):
        """SPICE text of the transient form (the exact line has no SPICE element)."""
        return [ln for e in self.transient_form(getattr(self, "f_max", None)) for ln in e.spice(nm)]


class SParamElement(Element):
    """N-port from a Network's S-parameters (frequency domain only).

    Port k is (``nodes[2k]``, ``nodes[2k+1]``) with a branch current flowing into the + node.
    Branch row k is ``(F - S F) v - (F Zr + S F Zr) i = 0``, F = diag(1 / (2 sqrt(z0))): the wave
    relation b = S a written so it never needs Z or Y (an ideal thru or short is fine).
    At DC (operating point) S is the real part at the lowest frequency in the data.
    """

    ac_only = True
    time_varying = True
    has_history = True

    def __init__(self, name, nodes, network):
        super().__init__(name, nodes)
        self.net = network
        self.n_branch = network.n_ports
        self.dc = False

    def _stamp_s(self, s, Y):
        n = self.n_branch
        z0 = self.net.z0
        fdiag = 1.0 / (2.0 * np.sqrt(z0))
        a_v = np.diag(fdiag) - s * fdiag[None, :]
        a_i = -(np.diag(fdiag * z0) + s * (fdiag * z0)[None, :])
        for r in range(n):
            row = self.br[r]
            for m in range(n):
                p, q = self.ix[2 * m], self.ix[2 * m + 1]
                Y.add(row, p, a_v[r, m])
                Y.add(row, q, -a_v[r, m])
                Y.add(row, self.br[m], a_i[r, m])

    def stamp_static(self, G, C):
        for k in range(self.n_branch):
            G.add(self.ix[2 * k], self.br[k], 1.0)
            G.add(self.ix[2 * k + 1], self.br[k], -1.0)

    def stamp_tv(self, t, G):
        if self.dc:
            self._stamp_s(self.net.s[0].real, G)

    def stamp_ac(self, w, Y):
        self._stamp_s(self._s_at(w / (2 * np.pi)), Y)

    s_override = None  # an (n, n) S used instead of the data outside its data range

    def _s_at(self, f):
        """S interpolated at ``f``, cached (sweeps and envelope snapshots revisit frequencies).
        With :attr:`s_override` set, frequencies outside the network's data range use it."""
        if self.s_override is not None and not self.net.in_data(f):
            return self.s_override
        cache = self.__dict__.setdefault("_scache", {})
        s = cache.get(f)
        if s is None:
            if len(cache) > 8192:
                cache.clear()
            s = cache[f] = self.net.interp([f]).s[0]
        return s

    def init_history(self, x):
        pass

    def spice(self, nm):
        raise NotImplementedError(f"{self.name}: S-parameter block has no SPICE form yet")


class RFPort(Element):
    """RF source or load: ``z0`` from ``nodes[0]`` to ``nodes[1]`` (RF side only).

    A source also has carriers ``f`` (a tuple, Hz) and ``amp(t)``, the open-circuit peak phasor of its
    Thevenin voltage (complex volts), driven in the envelope as the Norton current amp / z0.
    ``active`` False removes the termination (an S-parameter snapshot puts its own there).
    """

    ac_only = True

    def __init__(self, name, nodes, z0, f=None, amp=None):
        super().__init__(name, nodes)
        self.z0, self.f, self.amp = float(z0), f, amp
        self.active = True

    def stamp_ac(self, w, Y):
        if self.active:
            Y.conductance(self.ix[0], self.ix[1], 1.0 / self.z0)

    def spice(self, nm):
        """Its termination: ``z0`` (a source's carriers have no SPICE form; in AC and
        S-parameter work it is the termination only)."""
        if not self.active:
            return []
        return [f"R{self.name} {nm(self.nodes[0])} {nm(self.nodes[1])} {self.z0:.15g}"]


class StateSParam(SParamElement):
    """S-parameter N-port whose matrix the owning block sets from its state (RF side only).

    ``s_func(f)`` returns S at frequency ``f`` (Hz); ``self.net`` gives the reference
    impedances and the matrix used at the DC operating point.
    """

    def __init__(self, name, nodes, network, s_func):
        super().__init__(name, nodes, network)
        self.s_func = s_func

    def stamp_ac(self, w, Y):
        self._stamp_s(np.asarray(self.s_func(w / (2 * np.pi)), dtype=complex), Y)
