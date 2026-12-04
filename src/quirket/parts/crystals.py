"""Quartz crystals and monolithic crystal filters.

:class:`Crystal` is the Butterworth-Van Dyke equivalent: a motional arm (``lm``, ``cm``,
``rm``) in parallel with the holder capacitance ``c0``. A crystal is ordered at a frequency
``f`` with a load capacitance ``cl`` (or for series resonance, ``cl`` = 0); its series
resonance then lies at f / (1 + cm / (2 (c0 + cl))) and lm follows from cm.

Data sheets give ESR and C0 as maxima and rarely give the motional capacitance at all. What
the model takes when they do not:

- ``rm``: the data sheet's maximum ESR for the frequency and mode (a bound: real parts are
  usually lower). Given as a parameter, so a bench can sweep it.
- ``c0``: the data sheet's maximum C0 (a bound).
- ``cm``: no typical value exists across makers. CTS "Crystal Basics" (J. Metzler, M. Ko,
  CTS application note) gives 0.005 to 0.030 pF for AT-cut fundamentals and the fundamental's
  value over the overtone number squared for overtones. ``cm`` has no default: a board
  states it (a measurement, or a value from the range), and :data:`CM_RANGE` holds the
  range so a test can report a result for both ends (:func:`cm_corners`).

:class:`CoupledResonatorFilter` is a two-pole monolithic crystal filter (MCF) made from its
data sheet: centre ``f0``, 3 dB bandwidth ``bw``, insertion loss ``il_db`` and the
termination ``r_term`` // ``c_term``. The equivalent is two motional arms joined by a shunt
coupling capacitor, synthesised as a maximally flat (Butterworth) pair between ``r_term``
loads: lm = r_term q1 / (2 pi bw), coupling cm / cc = k12 bw / f0 with the normalised
q1 = k12^-1 = sqrt(2); the motional resistance is set so the loss at f0 is ``il_db``. The
port capacitance the termination's ``c_term`` absorbs is the filter's own (``c_port``), so
with a load of r_term // c_term the response is the data sheet's. Ripple, stop-band floor and
spurious modes are not modelled (``spurious``: not in the model).

Model note: vault/Shared/Models/Crystals.md.
"""

from __future__ import annotations

import math
import warnings

from quirket.core.block import Analog, Block, Param

# AT-cut motional capacitance, fundamental (CTS "Crystal Basics"): F
CM_RANGE = (5e-15, 30e-15)


def cm_corners(overtone: int = 1) -> tuple[float, float]:
    """The motional-capacitance range for an AT-cut crystal at ``overtone``."""
    return CM_RANGE[0] / overtone**2, CM_RANGE[1] / overtone**2


def series_frequency(f: float, cm: float, c0: float, cl: float) -> float:
    """Series resonance of a crystal ordered at ``f`` with load ``cl`` (0: series). Exact for
    the lossless BVD: the load resonance is fs sqrt(1 + cm / (c0 + cl)); the usual
    fs (1 + cm / (2 (c0 + cl))) is its first-order form."""
    if not cl:
        return f
    return f / math.sqrt(1 + cm / (c0 + cl))


class Crystal(Block):
    """Quartz crystal, Butterworth-Van Dyke: ``lm``-``cm``-``rm`` in parallel with ``c0``.
    ``f`` is the ordered frequency at load ``cl`` (0: series resonance); ``lm`` follows from
    ``cm`` unless given. A third pin (``CASE``, a grounded can) carries nothing."""
    confidence = "bounds"

    category = "crystal"
    p1 = Analog(number="1")
    p2 = Analog(number="2")
    CASE = Analog(number="3")

    f = Param(10e6, "Hz", "ordered frequency (at load cl)")
    cl = Param(0.0, "F", "load capacitance the frequency is ordered at (0: series resonance)")
    cm = Param(0.0, "F", "motional capacitance (no default: see the module notes)")
    lm = Param(0.0, "H", "motional inductance (0: from f, cl, cm and c0)")
    rm = Param(25.0, "ohm", "motional resistance (data sheet: maximum ESR)")
    c0 = Param(5e-12, "F", "holder (shunt) capacitance (data sheet: maximum C0)")
    overtone = Param(1, "", "mode: 1 fundamental, 3 third overtone ...")

    def motional(self) -> tuple[float, float]:
        """(lm, cm)."""
        cm = float(self.cm)
        if not cm and not self.lm:
            raise ValueError(f"{self.name}: give cm (or lm): the data sheet's motional "
                             f"capacitance, a measurement, or a value from "
                             f"{cm_corners(int(self.overtone))} F (CTS 'Crystal Basics')")
        if self.lm:
            lm = float(self.lm)
            cm = cm or 1 / ((2 * math.pi * float(self.f)) ** 2 * lm)
            return lm, cm
        fs = series_frequency(float(self.f), cm, float(self.c0), float(self.cl))
        return 1 / ((2 * math.pi * fs) ** 2 * cm), cm

    def build(self, b):
        lm, cm = self.motional()
        b.series_rlc(self.p1, self.p2, float(self.rm), lm, cm, name=f"{self.name}.M")
        if self.c0:
            b.capacitor(self.p1, self.p2, float(self.c0), name=f"{self.name}.C0")


class CoupledResonatorFilter(Block):
    """Two-pole monolithic crystal filter from its data sheet (see the module notes). Pins:
    IN, OUT and GND (the case and common pins).

    Four-pole filters are sold as matched pairs of two-pole units joined OUT to OUT with a
    capacitor to ground, and their data sheet gives the pair's figures. With ``c_join`` (that
    capacitor, as fitted on the board) each unit is solved so that the pair, joined by it,
    meets ``bw``, ``il_db`` and ``f0``; the board carries the capacitor itself."""
    confidence = "fitted"

    category = "filter"
    IN = Analog(number="1")
    OUT = Analog(number="2")
    GND = Analog(number="3")

    f0 = Param(45e6, "Hz", "centre frequency")
    bw = Param(15e3, "Hz", "3 dB bandwidth (whole width)")
    il_db = Param(2.0, "dB", "insertion loss at f0 between its terminations")
    r_term = Param(650.0, "ohm", "termination resistance (data sheet)")
    c_term = Param(0.0, "F", "termination's parallel capacitance (data sheet)")
    c_port = Param(0.0, "F", "the filter's own port capacitance (0: the data sheet gives none)")
    c_join = Param(0.0, "F", "for one unit of a pair: the joining capacitor (0: a single unit)")

    def s21(self, f, v=None):
        """|S21| between ``r_term`` // ``c_term`` terminations (ABCD, no circuit needed)."""
        import numpy as np

        v = v or self.values()
        w = 2 * np.pi * np.asarray(f, float)
        r = float(self.r_term)
        zarm = v["rm"] + 1j * w * v["lm"] + 1 / (1j * w * v["cm"])
        ycp = 1j * w * float(self.c_port)
        one, zero = np.ones_like(w), np.zeros_like(w)

        def mul(a, b_):
            return [[a[0][0] * b_[0][0] + a[0][1] * b_[1][0], a[0][0] * b_[0][1] + a[0][1] * b_[1][1]],
                    [a[1][0] * b_[0][0] + a[1][1] * b_[1][0], a[1][0] * b_[0][1] + a[1][1] * b_[1][1]]]

        shunt = lambda y: [[one, zero], [y, one]]
        series = lambda z: [[one, z], [zero, one]]
        unit = (series(zarm), shunt(1j * w * v["cc"]), series(zarm))
        chain = [shunt(ycp), *unit, shunt(ycp)]
        if self.c_join:  # the pair: unit, joining capacitor, the unit reversed (it is symmetric)
            chain = [shunt(ycp), *unit, shunt(2 * ycp + 1j * w * float(self.c_join)), *unit,
                     shunt(ycp)]
        m = chain[0]
        for blk in chain[1:]:
            m = mul(m, blk)
        yl = 1 / r + 1j * w * float(self.c_term)  # the termination on each side
        zs = 1 / yl
        a_, b_, c_, d_ = m[0][0], m[0][1], m[1][0], m[1][1]
        vout_over_vs = zs / (a_ * zs + b_ + (c_ * zs + d_) * zs)
        return np.abs(2 * vout_over_vs)

    def values(self) -> dict:
        """lm, cm (each arm), cc, rm: a maximally flat pair whose 3 dB width is ``bw`` and
        whose loss at ``f0`` is ``il_db`` between the data sheet's terminations (solved
        numerically from the textbook start: lm = r q1 / (2 pi bw), cm / cc = k12 bw / f0,
        q1 = sqrt(2), k12 = 1 / sqrt(2))."""
        import numpy as np
        from scipy.optimize import brentq, fsolve

        if getattr(self, "_vals", None) is not None:
            return self._vals
        f0, bw, r = float(self.f0), float(self.bw), float(self.r_term)
        w0 = 2 * math.pi * f0
        il = 10 ** (-float(self.il_db) / 20)

        def make(x):
            lm = r * math.sqrt(2) / (2 * math.pi * bw) * x[0]
            cc = 1 / (w0 * w0 * lm) / (bw / f0 / math.sqrt(2)) * x[1]
            # each arm's resonance with the coupling capacitor and the port reactance in its
            # mesh sits at f0: 1/cm = w0^2 lm - 1/cc  (the arm sees cc to ground)
            # x[2] pulls the arms' tuning so the passband stays centred on terminations
            # that carry capacitance
            wa = w0 * (1 + x[2] * bw / f0)
            cm = 1 / (wa * wa * lm - 1 / cc)
            return {"lm": lm, "cm": cm, "cc": cc, "rm": x[3] if len(x) > 3 else 0.0}

        def edges(v):
            ff = f0 + np.linspace(-4 * bw, 4 * bw, 8001)
            g = self.s21(ff, v)
            k = int(np.argmax(g))
            top = float(g[k])
            half = top / math.sqrt(2)
            cut = lambda x: float(self.s21([x], v)[0]) - half
            above = np.flatnonzero(g >= half)
            i, j = above[0], above[-1]
            lo = brentq(cut, ff[i - 1], ff[i], xtol=1e-3) if i > 0 else ff[0]
            hi = brentq(cut, ff[j], ff[j + 1], xtol=1e-3) if j < ff.size - 1 else ff[-1]
            return lo, hi, top, float(self.s21([f0], v)[0])

        def resid(x):
            v = make(x)
            lo, hi, top, mid = edges(v)
            return [(hi - lo) / bw - 1, mid / top - 1, ((hi + lo) / 2 - f0) / bw]

        with warnings.catch_warnings():  # the shape alone: a start for the full solve below
            warnings.simplefilter("ignore", RuntimeWarning)
            x = fsolve(resid, [1.0, 1.0, 0.0], xtol=1e-6)
        v = make(x)
        if il < 1:
            def loss(rm):
                v["rm"] = rm
                return float(self.s21([f0], v)[0]) - il
            v["rm"] = brentq(loss, 0.0, 10 * r)
            # then all four together: the loss moves the shape and the shape the loss
            x = fsolve(lambda y: [*resid(y), float(self.s21([f0], make(y))[0]) / il - 1],
                       [*x, v["rm"]], xtol=1e-8)
            v = make(x)
        self._vals = v
        return v

    def build(self, b):
        v = self.values()
        mid = b.node("mid")
        for i, port in enumerate((self.IN, self.OUT)):
            b.series_rlc(port, mid, v["rm"], v["lm"], v["cm"], name=f"{self.name}.M{i}")
            if self.c_port:
                b.capacitor(port, self.GND, float(self.c_port), name=f"{self.name}.Cp{i}")
        b.capacitor(mid, self.GND, v["cc"], name=f"{self.name}.Cc")
