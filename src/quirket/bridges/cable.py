"""Twisted-pair cable blocks.

Two models (vault/Milestones/M1-RS422-channel/Decisions/Bridges - cable.md):

* ``model="lossless"``: one lossless line, method of characteristics (a delay and two
  impedances). Exact for a lossless line at any step size up to the delay.
* ``model="lossy"``: the line is cut into ``segments`` lossless sections; between sections sit
  the section's series resistance (skin effect as an R + parallel R-L ladder fitted to R(f)) and
  shunt dielectric loss (series R-C branches fitted to G(f) = 2 pi f C tan d). The ladders are
  fitted once by non-negative least squares on log-spaced frequencies.

The line is a balanced (differential) two-port: the current into a1 returns out of b1. Common
mode is not propagated; the board's bias network and the driver set it.

Default parameters describe a generic 24 AWG, 120 ohm, PE-insulated twisted pair (assumption,
confirmed: no; see vault/Shared/Models/Cable 24AWG 120 ohm.md). Replace with a cable datasheet.
"""

from __future__ import annotations

import math

import numpy as np

from quirket.core.block import Analog, Block, Param

MU0 = 4e-7 * math.pi
C0 = 299_792_458.0


def skin_resistance(f, r_dc, radius, rho=1.72e-8):
    """Loop resistance per metre vs frequency for round copper wire (smooth skin-effect form)."""
    f = np.asarray(f, dtype=float)
    delta = np.sqrt(rho / (math.pi * np.maximum(f, 1e-30) * MU0))
    x = radius / (2 * delta)
    return r_dc * np.sqrt(1.0 + x**2)


def fit_series_ladder(f, r_target, r_dc, corners):
    """Fit R_dc + sum_k (R_k || L_k) to the real part ``r_target(f)``.

    Re{R_k || jwL_k} = R_k (f/f_k)^2 / (1 + (f/f_k)^2) with L_k = R_k / (2 pi f_k): linear in R_k,
    so a non-negative least-squares fit on relative error gives the ladder.
    Returns (list of (R_k, L_k), relative rms error).
    """
    from scipy.optimize import nnls

    f = np.asarray(f, float)
    basis = np.array([(f / fk) ** 2 / (1 + (f / fk) ** 2) for fk in corners]).T
    w = 1.0 / r_target
    coef, _ = nnls(basis * w[:, None], (r_target - r_dc) * w)
    model = r_dc + basis @ coef
    err = float(np.sqrt(np.mean(((model - r_target) / r_target) ** 2)))
    return [(rk, rk / (2 * math.pi * fk)) for rk, fk in zip(coef, corners) if rk > 0], err


def fit_shunt_ladder(f, g_target, corners):
    """Fit sum_k (series R_k C_k) to G(f); Re Y_k = g_k (f/f_k)^2/(1+(f/f_k)^2), C_k = g_k/(2 pi f_k).

    Returns (list of (R_k, C_k), relative rms error).
    """
    from scipy.optimize import nnls

    f = np.asarray(f, float)
    basis = np.array([(f / fk) ** 2 / (1 + (f / fk) ** 2) for fk in corners]).T
    w = 1.0 / g_target
    coef, _ = nnls(basis * w[:, None], g_target * w)
    model = basis @ coef
    err = float(np.sqrt(np.mean(((model - g_target) / g_target) ** 2)))
    return [(1.0 / gk, gk / (2 * math.pi * fk)) for gk, fk in zip(coef, corners) if gk > 0], err


class TwistedPair(Block):
    """Differential twisted pair: (a1, b1) at the driver end, (a2, b2) at the far end."""

    category = "line"

    a1 = Analog()
    b1 = Analog()
    a2 = Analog()
    b2 = Analog()

    length = Param(10.0, "m", "cable length")
    z0 = Param(120.0, "ohm", "differential characteristic impedance")
    delay_per_m = Param(1 / (0.66 * C0), "s/m", "propagation delay (velocity factor 0.66)")
    model = Param("lossless", "", "'lossless' or 'lossy'")
    # lossy model -------------------------------------------------------------------------------
    r_dc = Param(2 * 84.2e-3, "ohm/m", "loop DC resistance (2 x 24 AWG solid Cu, 20 C)")
    wire_radius = Param(0.2555e-3, "m", "conductor radius (24 AWG)")
    tan_d = Param(0.0, "", "dielectric loss tangent; 0 leaves dielectric loss out (see note)")
    segments = Param(None, "", "lossless sections in the lossy model (None: one per 5 m, >= 4)")
    f_min = Param(10e3, "Hz", "low end of the loss fit")
    f_max = Param(300e6, "Hz", "high end of the loss fit")
    r_cm = Param(10e6, "ohm", "leak from each inner section node to GND (defines common mode)")

    def n_segments(self) -> int:
        if self.segments:
            return int(self.segments)
        return max(4, math.ceil(self.length / 5.0))

    def loss_ladders(self):
        """(series ladder per metre, shunt ladder per metre, fit errors)."""
        f = np.logspace(math.log10(self.f_min), math.log10(self.f_max), 200)
        r = skin_resistance(f, self.r_dc, self.wire_radius)
        n_dec = math.log10(self.f_max / self.f_min)
        corners = list(np.logspace(math.log10(self.f_min * 3), math.log10(self.f_max),
                                   max(3, round(n_dec * 1.5))))
        series, e_r = fit_series_ladder(f, r, self.r_dc, corners)
        c = self.delay_per_m / self.z0
        g = 2 * math.pi * f * c * self.tan_d
        if not self.tan_d:
            return series, [], e_r, 0.0
        shunt, e_g = fit_shunt_ladder(f, g, list(np.logspace(math.log10(self.f_min * 3),
                                                             math.log10(self.f_max), 4)))
        return series, shunt, e_r, e_g

    def build(self, b):
        td = self.length * self.delay_per_m
        if self.model == "lossless":
            b.tline(self.a1, self.b1, self.a2, self.b2, self.z0, td, name=self.name)
            return
        if self.model != "lossy":
            raise ValueError(f"{self.name}: model must be 'lossless' or 'lossy'")
        n = self.n_segments()
        seg_len = self.length / n
        series, shunt, _, _ = self.loss_ladders()
        a_prev, b_prev = self.a1.net, self.b1.net
        for k in range(n):
            # series loss at the start of each section, alternating legs keeps the pair balanced
            leg_in = a_prev if k % 2 == 0 else b_prev
            mid = b.node(f"s{k}r")
            b.resistor(leg_in, mid, self.r_dc * seg_len, name=f"{self.name}.r{k}")
            node = mid
            for j, (rk, lk) in enumerate(series):
                nxt = b.node(f"s{k}x{j}")
                b.resistor(node, nxt, rk * seg_len, name=f"{self.name}.rs{k}_{j}")
                b.inductor(node, nxt, lk * seg_len, name=f"{self.name}.ls{k}_{j}")
                node = nxt
            if k % 2 == 0:
                a_in, b_in = node, b_prev
            else:
                a_in, b_in = a_prev, node
            # shunt dielectric loss across the pair
            for j, (rk, ck) in enumerate(shunt):
                m = b.node(f"s{k}g{j}")
                b.resistor(a_in, m, rk / seg_len, name=f"{self.name}.rg{k}_{j}")
                b.capacitor(m, b_in, ck * seg_len, name=f"{self.name}.cg{k}_{j}")
            last = k == n - 1
            a_out = self.a2.net if last else b.node(f"s{k}a")
            b_out = self.b2.net if last else b.node(f"s{k}b")
            b.tline(a_in, b_in, a_out, b_out, self.z0, td / n, name=f"{self.name}.t{k}")
            if not last:
                # the lossless sections carry no common mode; without a reference the inner
                # nodes' common-mode voltage is set only by gmin and the solver chases noise.
                b.resistor(a_out, "GND", self.r_cm, name=f"{self.name}.ka{k}")
                b.resistor(b_out, "GND", self.r_cm, name=f"{self.name}.kb{k}")
            a_prev, b_prev = a_out, b_out
