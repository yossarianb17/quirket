"""Transmission-line models in the frequency domain: ideal TEM, lossy RLGC, microstrip.

Decision: vault/Milestones/M6-rf/Decisions/RF - line models.md.

Every model reduces to a characteristic impedance ``zc(f)`` and a propagation constant
``gamma(f) = alpha + j beta`` per metre; :func:`line_s` turns those into two-port S-parameters
with a closed form that stays finite for long, lossy lines (no cosh overflow).

Microstrip formulas
-------------------
* Quasi-static Z0 and effective permittivity with strip-thickness correction:
  E. Hammerstad and O. Jensen, "Accurate models for microstrip computer-aided design",
  IEEE MTT-S Int. Microwave Symp. Digest, 1980, pp. 407-409.
* Dispersion of effective permittivity and impedance: M. Kirschning and R. H. Jansen,
  "Accurate model for effective dielectric constant of microstrip with validity up to
  millimetre-wave frequencies", Electronics Letters 18(6), 1982; and M. Kirschning,
  R. H. Jansen, "Accurate wide-range design equations for the frequency-dependent
  characteristic of parallel coupled microstrip lines", IEEE T-MTT 32(1), 1984 (Z0 part as
  restated in the Qucs technical documentation, section "Microstrip line").
* Conductor loss (Hammerstad-Jensen 1980): ``alpha_c = Rs / (Z0 w) * Ki * Kr`` with current
  distribution factor ``Ki = exp(-1.2 (Z0 / eta0)^0.7)`` and Hammerstad-Bekkadal roughness factor
  ``Kr = 1 + (2/pi) atan(1.4 (rough/delta)^2)``. Valid when the copper is thicker than about
  three skin depths.
* Dielectric loss: ``alpha_d = pi f / c * er / sqrt(ereff) * (ereff - 1) / (er - 1) * tan_d``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from quirket.rf.network import Network, _as_z0, renormalize_s

C0 = 299_792_458.0
MU0 = 4e-7 * np.pi
ETA0 = MU0 * C0  # free-space impedance, about 376.73 ohm
RHO_CU = 1.72e-8  # annealed copper, ohm m (IACS 100 %)


def line_s(zc, gamma_l, z0=50.0):
    """S of a uniform line with characteristic impedance ``zc`` and total ``gamma * length``.

    Arrays broadcast over frequency. Reference ``z0`` may be one value or one per port.
    """
    zc = np.asarray(zc, dtype=complex)
    gl = np.asarray(gamma_l, dtype=complex)
    zc, gl = np.broadcast_arrays(zc, gl)
    z0 = _as_z0(z0, 2)
    zr = z0[0]
    g = (zc - zr) / (zc + zr)
    p = np.exp(-gl)
    den = 1.0 - g * g * p * p
    s = np.empty(zc.shape + (2, 2), dtype=complex)
    s[..., 0, 0] = s[..., 1, 1] = g * (1.0 - p * p) / den
    s[..., 0, 1] = s[..., 1, 0] = p * (1.0 - g * g) / den
    if z0[1] != z0[0]:
        s = renormalize_s(s, [zr, zr], z0)
    return s


def ideal(f, zc=50.0, delay=None, length=None, eps_eff=1.0, z0=50.0, name="line") -> Network:
    """Lossless TEM line given by its ``delay`` (s) or by ``length`` (m) and ``eps_eff``."""
    f = np.asarray(f, dtype=float)
    if (delay is None) == (length is None):
        raise ValueError("give delay or length")
    td = delay if delay is not None else length * np.sqrt(eps_eff) / C0
    s = line_s(np.full(f.shape, zc, dtype=complex), 2j * np.pi * f * td, z0)
    return Network(f, s, z0, name)


@dataclass
class RLGC:
    """Per-metre line constants. ``r_skin`` adds ``r_skin * sqrt(f)`` ohm/m (skin effect);
    ``tan_d`` adds ``2 pi f c tan_d`` S/m (dielectric loss)."""

    r: float = 0.0
    l: float = 250e-9
    g: float = 0.0
    c: float = 100e-12
    r_skin: float = 0.0
    tan_d: float = 0.0

    def series(self, f):
        w = 2 * np.pi * np.asarray(f, dtype=float)
        return self.r + self.r_skin * np.sqrt(np.asarray(f, dtype=float)) + 1j * w * self.l

    def shunt(self, f):
        w = 2 * np.pi * np.asarray(f, dtype=float)
        return self.g + w * self.c * self.tan_d + 1j * w * self.c

    def zc(self, f):
        return np.sqrt(self.series(f) / self.shunt(f))

    def gamma(self, f):
        gm = np.sqrt(self.series(f) * self.shunt(f))
        return np.where(gm.real < 0, -gm, gm)

    def r_dc(self) -> float:
        return self.r

    def network(self, f, length, z0=50.0, name="rlgc") -> Network:
        f = np.asarray(f, dtype=float)
        return Network(f, line_s(self.zc(f), self.gamma(f) * length, z0), z0, name)


# microstrip ----------------------------------------------------------------------------------------
def _hj_z01(u):
    """Hammerstad-Jensen impedance of a zero-thickness strip in air."""
    fu = 6.0 + (2 * np.pi - 6.0) * np.exp(-((30.666 / u) ** 0.7528))
    return ETA0 / (2 * np.pi) * np.log(fu / u + np.sqrt(1.0 + (2.0 / u) ** 2))


def _hj_ereff(u, er):
    a = (1.0 + np.log((u**4 + (u / 52.0) ** 2) / (u**4 + 0.432)) / 49.0
         + np.log(1.0 + (u / 18.1) ** 3) / 18.7)
    b = 0.564 * ((er - 0.9) / (er + 3.0)) ** 0.053
    return (er + 1.0) / 2.0 + (er - 1.0) / 2.0 * (1.0 + 10.0 / u) ** (-a * b)


@dataclass
class Microstrip:
    """Single microstrip line on a substrate.

    w, h, t in metres (strip width, substrate height, copper thickness); ``er`` and ``tan_d`` of
    the substrate (frequency invariant); ``rho`` conductor resistivity; ``rough`` RMS roughness.
    Validity of the static model: 0.01 <= w/h <= 100, er <= 128 (Hammerstad-Jensen);
    dispersion: f h <= 25 GHz mm (Kirschning-Jansen).
    """

    w: float
    h: float
    er: float
    t: float = 0.0
    tan_d: float = 0.0
    rho: float = RHO_CU
    rough: float = 0.0

    # quasi-static ------------------------------------------------------------------------
    def _widths(self):
        u = self.w / self.h
        if self.t <= 0:
            return u, u
        th = self.t / self.h
        du1 = th / np.pi * np.log(1.0 + 4.0 * np.e / (th / np.tanh(np.sqrt(6.517 * u)) ** 2))
        dur = 0.5 * (1.0 + 1.0 / np.cosh(np.sqrt(self.er - 1.0))) * du1
        return u + du1, u + dur

    def static(self):
        """(Z0, ereff) at zero frequency, thickness corrected."""
        u1, ur = self._widths()
        ere = _hj_ereff(ur, self.er)
        z0 = _hj_z01(ur) / np.sqrt(ere)
        ere = ere * (_hj_z01(u1) / _hj_z01(ur)) ** 2
        return z0, ere

    # dispersion (Kirschning-Jansen) -----------------------------------------------------------
    def eps_eff(self, f):
        f = np.asarray(f, dtype=float)
        _, e0 = self.static()
        u, er = self.w / self.h, self.er
        fn = f * self.h * 1e-6  # GHz mm
        p1 = (0.27488 + (0.6315 + 0.525 / (1.0 + 0.0157 * fn) ** 20) * u
              - 0.065683 * np.exp(-8.7513 * u))
        p2 = 0.33622 * (1.0 - np.exp(-0.03442 * er))
        p3 = 0.0363 * np.exp(-4.6 * u) * (1.0 - np.exp(-((fn / 38.7) ** 4.97)))
        p4 = 1.0 + 2.751 * (1.0 - np.exp(-((er / 15.916) ** 8)))
        p = p1 * p2 * ((0.1844 + p3 * p4) * fn) ** 1.5763
        return er - (er - e0) / (1.0 + p)

    def z0(self, f):
        f = np.asarray(f, dtype=float)
        z_s, e0 = self.static()
        ef = self.eps_eff(f)
        u, er = self.w / self.h, self.er
        fn = f * self.h * 1e-6
        r1 = 0.03891 * er**1.4
        r2 = 0.267 * u**7
        r3 = 4.766 * np.exp(-3.228 * u**0.641)
        r4 = 0.016 + (0.0514 * er) ** 4.524
        r5 = (fn / 28.843) ** 12
        r6 = 22.2 * u**1.92
        r7 = 1.206 - 0.3144 * np.exp(-r1) * (1.0 - np.exp(-r2))
        r8 = 1.0 + 1.275 * (1.0 - np.exp(-0.004625 * r3 * er**1.674 * (fn / 18.365) ** 2.745))
        r9 = (5.086 * r4 * r5 / (0.3838 + 0.386 * r4) * np.exp(-r6) / (1.0 + 1.2992 * r5)
              * (er - 1.0) ** 6 / (1.0 + 10.0 * (er - 1.0) ** 6))
        r10 = 0.00044 * er**2.136 + 0.0184
        r11 = (fn / 19.47) ** 6 / (1.0 + 0.0962 * (fn / 19.47) ** 6)
        r12 = 1.0 / (1.0 + 0.00245 * u**2)
        r13 = 0.9408 * ef**r8 - 0.9603
        r14 = (0.9408 - r9) * e0**r8 - 0.9603
        r15 = 0.707 * r10 * (fn / 12.3) ** 1.097
        r16 = 1.0 + 0.0503 * er**2 * r11 * (1.0 - np.exp(-((u / 15.0) ** 6)))
        r17 = r7 * (1.0 - 1.1241 * r12 / r16 * np.exp(-0.026 * fn**1.15656 - r15))
        return z_s * (r13 / r14) ** r17

    # loss -------------------------------------------------------------------------------
    def alpha_c(self, f):
        """Conductor loss, Np/m."""
        f = np.asarray(f, dtype=float)
        rs = np.sqrt(np.pi * f * MU0 * self.rho)
        k = 1.0
        if self.rough > 0:
            delta = np.sqrt(self.rho / (np.pi * np.maximum(f, 1e-30) * MU0))
            k = 1.0 + 2.0 / np.pi * np.arctan(1.4 * (self.rough / delta) ** 2)
        z = self.z0(f)
        ki = np.exp(-1.2 * (z / ETA0) ** 0.7)  # current distribution factor (Hammerstad-Jensen)
        return rs / (z * self.w) * ki * k

    def alpha_d(self, f):
        """Dielectric loss, Np/m."""
        f = np.asarray(f, dtype=float)
        ef = self.eps_eff(f)
        return (np.pi * f / C0 * self.er / np.sqrt(ef) * (ef - 1.0) / (self.er - 1.0)
                * self.tan_d)

    def gamma(self, f):
        f = np.asarray(f, dtype=float)
        beta = 2 * np.pi * f / C0 * np.sqrt(self.eps_eff(f))
        return self.alpha_c(f) + self.alpha_d(f) + 1j * beta

    def zc(self, f):
        """Complex characteristic impedance of the lossy line.

        From the equivalent per-metre constants of a quasi-TEM line: ``R = 2 alpha_c Z0``,
        ``G = 2 alpha_d / Z0`` with ``L``, ``C`` from Z0 and ereff, which gives
        ``Zc = Z0 sqrt((1 - 2j alpha_c / beta) / (1 - 2j alpha_d / beta))``.
        """
        f = np.asarray(f, dtype=float)
        beta = 2 * np.pi * np.maximum(f, 1e-3) / C0 * np.sqrt(self.eps_eff(f))
        return self.z0(f) * np.sqrt((1 - 2j * self.alpha_c(f) / beta)
                                    / (1 - 2j * self.alpha_d(f) / beta))

    def r_dc(self) -> float:
        return self.rho / (self.w * self.t) if self.t > 0 else 0.0

    def network(self, f, length, z0=50.0, name="mline") -> Network:
        f = np.asarray(f, dtype=float)
        return Network(f, line_s(self.zc(f), self.gamma(f) * length, z0), z0, name)

    def width_for(self, z_target: float, f: float = 0.0) -> float:
        """Strip width giving ``z_target`` ohm at frequency ``f`` (bisection on w)."""
        lo, hi = 1e-3 * self.h, 50 * self.h
        for _ in range(200):
            mid = np.sqrt(lo * hi)
            z = float(Microstrip(mid, self.h, self.er, self.t).z0(np.array([f]))[0])
            if z > z_target:
                lo = mid
            else:
                hi = mid
        return float(np.sqrt(lo * hi))
