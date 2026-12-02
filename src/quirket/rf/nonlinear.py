"""Memoryless band-pass nonlinearities on complex envelopes (M6 stage C1).

Decision: vault/Milestones/M6-rf/Decisions/RF - nonlinear.md.

Convention: an envelope ``x`` is complex baseband in sqrt(watts) around a carrier, so a single
tone of power P has |x| = sqrt(P). A block maps ``y = g(|x|) x`` sample by sample: AM/AM is
|g|, AM/PM is arg g. Several signals in one envelope (a wanted signal and interferers at other
offsets) pass through together, so gain compression by a strong signal (desensitisation),
cross-modulation and intermodulation products that land near the carrier come out of the same
call. This is the first-zone model of a band-pass device: harmonics and products near DC or 2 fc
are not represented. For a passband polynomial v_out = a1 v + a3 v^3 + a5 v^5 it is exact
(:meth:`Compression.from_poly`).

Two-tone convention: with two equal tones of P each at the input, IIP3 (per tone) is where the
extrapolated fundamental and third-order products are equal; OIP3 = G IIP3.
"""

from __future__ import annotations

import numpy as np


def dbm_to_w(p_dbm):
    return 1e-3 * 10.0 ** (np.asarray(p_dbm, dtype=float) / 10.0)


def w_to_dbm(p_w):
    return 10.0 * np.log10(np.maximum(np.asarray(p_w, dtype=float), 1e-300) / 1e-3)


class Nonlinear:
    """Base class: ``gain(a)`` complex gain at envelope amplitude ``a`` (sqrt W)."""

    name = ""

    def gain(self, a) -> np.ndarray:
        raise NotImplementedError

    def apply(self, x) -> np.ndarray:
        x = np.asarray(x, dtype=complex)
        return x * self.gain(np.abs(x))

    @property
    def g0(self) -> complex:
        return complex(np.atleast_1d(self.gain(np.array([0.0])))[0])

    def noise_power_gain(self, a) -> float:
        """Power gain a small noise sees on top of a signal with amplitudes ``a`` (samples):
        mean over samples of (|g|^2 + |g + a g'|^2) / 2 (in-phase noise sees the slope of the
        AM/AM curve, quadrature noise its ratio; AM/PM neglected here)."""
        a = np.asarray(a, dtype=float)
        da = 1e-6 * max(float(np.max(a)), 1e-12)
        g = self.gain(a)
        slope = np.abs(self.gain(a + da) * (a + da)) - np.abs(self.gain(np.maximum(a - da, 0)) *
                                                              np.maximum(a - da, 0))
        inc = slope / (2 * da)
        return float(np.mean((np.abs(g) ** 2 + inc ** 2) / 2.0))

    # characterisation --------------------------------------------------------------------
    def pout_dbm(self, pin_dbm) -> np.ndarray:
        """Single-tone output power (dBm) for input powers ``pin_dbm``."""
        a = np.sqrt(dbm_to_w(pin_dbm))
        return w_to_dbm(np.abs(self.gain(a) * a) ** 2)

    def p1db(self) -> tuple[float, float]:
        """(input, output) 1 dB compression points in dBm, single tone."""
        g0 = 20 * np.log10(abs(self.g0))
        lo, hi = -100.0, 60.0
        for _ in range(200):
            mid = (lo + hi) / 2
            if g0 - (self.pout_dbm(mid) - mid) < 1.0:
                lo = mid
            else:
                hi = mid
        return lo, float(self.pout_dbm(lo))

    def two_tone(self, pin_dbm_per_tone, spacing: float = 1e6, n: int = 4096):
        """Two equal tones at +-spacing/2 through the block, sampled over whole periods:
        (fundamental out per tone, lower IM3 out) in dBm."""
        fs = spacing * 16
        t = np.arange(n) / fs
        a = np.sqrt(dbm_to_w(pin_dbm_per_tone))
        x = a * (np.exp(1j * np.pi * spacing * t) + np.exp(-1j * np.pi * spacing * t))
        y = self.apply(x)
        spec = np.fft.fft(y) / n
        k = round(spacing / 2 / (fs / n))
        return float(w_to_dbm(abs(spec[k]) ** 2)), float(w_to_dbm(abs(spec[-3 * k]) ** 2))

    def oip3(self, pin_dbm_per_tone: float = -40.0) -> float:
        """OIP3 (dBm) from a two-tone test at ``pin_dbm_per_tone`` (keep it well below P1dB)."""
        fund, im3 = self.two_tone(pin_dbm_per_tone)
        return fund + (fund - im3) / 2.0


class Compression(Nonlinear):
    """Amplifier AM/AM (and optional AM/PM) from datasheet numbers.

    ``g(a) = G0 (1 + beta a^2 + (a / a_s)^(2p))^(-1/(2p))``: beta sets the third-order term
    (OIP3), a_s and p the saturation (P1dB, knee sharpness p; by default the smoothest
    p >= 2 that fits both numbers). AM/PM: ``am_pm_deg`` at the output
    P1dB, proportional to the compression elsewhere.
    """

    def __init__(self, gain_db: float, oip3_dbm: float | None = None,
                 p1db_dbm: float | None = None, p: float | None = None,
                 am_pm_deg: float = 0.0, name: str = ""):
        self.gain_db, self.oip3_dbm, self.p1db_dbm = float(gain_db), oip3_dbm, p1db_dbm
        self.am_pm_deg, self.name = float(am_pm_deg), name
        self._g0 = 10.0 ** (self.gain_db / 20.0)
        g2 = self._g0 ** 2
        # u = P1dB_in / IIP3: the third-order term alone gives 2 p u of the 10^(p/10) - 1
        # that the base must reach at P1dB, so a P1dB close to OIP3 needs a sharper knee
        c = 0.0 if oip3_dbm is None else 1.0 / (dbm_to_w(oip3_dbm) / g2)  # 1 / IIP3 (1/W)
        a1 = None
        if p1db_dbm is not None:
            a1 = np.sqrt(dbm_to_w(p1db_dbm)) / (self._g0 * 10 ** (-1 / 20))

        def rest(pp):
            return 10 ** (pp / 10.0) - 1.0 - 2.0 * pp * c * a1 ** 2

        if p is None:
            # smoothest knee (from p = 2) that leaves the saturation term at least a fifth
            # of the base at P1dB; datasheets whose OIP3 is less than about 9.6 dB above
            # P1dB (a pure cubic) need it
            p = 2.0
            if a1 is not None:
                for pp in np.arange(2.0, 12.01, 0.25):
                    p = float(pp)
                    if rest(pp) >= 0.2 * (10 ** (pp / 10.0) - 1.0):
                        break
        self.p = float(p)
        self.beta = 2.0 * self.p * c  # small signal: g ~ G0 (1 - c a^2), IIP3 = 1 / c
        self.a_s = np.inf
        if a1 is not None:
            r = rest(self.p)
            if r <= 0:
                raise ValueError(
                    f"{name or 'amplifier'}: OIP3 {oip3_dbm} dBm compresses by more than 1 dB "
                    f"below the output P1dB {p1db_dbm} dBm at p = {self.p:g}; raise p (a "
                    "sharper knee) or check the numbers")
            self.a_s = a1 / r ** (1.0 / (2.0 * self.p))

    def _mag(self, a):
        a = np.asarray(a, dtype=float)
        sat = 0.0 if np.isinf(self.a_s) else (a / self.a_s) ** (2.0 * self.p)
        return self._g0 * (1.0 + self.beta * a ** 2 + sat) ** (-1.0 / (2.0 * self.p))

    def gain(self, a):
        m = self._mag(a)
        if not self.am_pm_deg:
            return m.astype(complex)
        comp = (1.0 - m / self._g0) / (1.0 - 10 ** (-1 / 20))
        return m * np.exp(1j * np.radians(self.am_pm_deg) * comp)

    @classmethod
    def from_poly(cls, a1: float, a3: float, a5: float = 0.0, z0: float = 50.0):
        """First-zone envelope of the passband polynomial v_out = a1 v + a3 v^3 + a5 v^5
        (volts across ``z0`` in and out)."""
        return Polynomial(a1, a3, a5, z0)

    def __repr__(self):
        return (f"Compression({self.name!r}, G {self.gain_db:g} dB, OIP3 {self.oip3_dbm} dBm, "
                f"P1dB {self.p1db_dbm} dBm, p {self.p:g})")


class Polynomial(Nonlinear):
    """Envelope of v_out = a1 v + a3 v^3 + a5 v^5 (passband volts across z0):
    g(a) = a1 + 3/4 a3 V^2 + 5/8 a5 V^4 with V = sqrt(2 z0) a the peak volts."""

    def __init__(self, a1, a3, a5=0.0, z0=50.0, name=""):
        self.a1, self.a3, self.a5, self.z0, self.name = a1, a3, a5, float(z0), name

    def gain(self, a):
        v2 = 2.0 * self.z0 * np.asarray(a, dtype=float) ** 2
        return (self.a1 + 0.75 * self.a3 * v2 + 0.625 * self.a5 * v2 ** 2).astype(complex)


class Limiter(Nonlinear):
    """Power limiter: insertion loss ``il_db`` at low level, output held near ``p_limit_dbm``
    above it (smoothness p): g(a) = G0 (1 + (a / a_s)^(2p))^(-1/(2p)), (G0 a_s)^2 = P_limit."""

    def __init__(self, il_db: float, p_limit_dbm: float, p: float = 3.0, name: str = ""):
        self.il_db, self.p_limit_dbm, self.p, self.name = float(il_db), float(p_limit_dbm), \
            float(p), name
        self._g0 = 10.0 ** (-self.il_db / 20.0)
        self.a_s = np.sqrt(dbm_to_w(p_limit_dbm)) / self._g0

    def gain(self, a):
        a = np.asarray(a, dtype=float)
        return (self._g0 * (1.0 + (a / self.a_s) ** (2 * self.p)) ** (-1.0 / (2 * self.p))
                ).astype(complex)

    def __repr__(self):
        return f"Limiter({self.name!r}, IL {self.il_db:g} dB, limit {self.p_limit_dbm:g} dBm)"
