"""Core materials whose permeability changes with frequency, as circuit elements.

A ferrite's complex permeability mu(f) = mu' - j mu'' (the maker's measured curve) sets a
winding's impedance Z = j w L0 mu(f), L0 = AL N^2 / mu_i being the same winding with mu = 1.
For transient work a table cannot be stamped, so :meth:`Material.fit` writes mu as a sum of
relaxations, mu(s) = mu_inf + sum_k dmu_k / (1 + s tau_k), with dmu_k >= 0 (non-negative
least squares over fixed, log-spaced tau_k). Each term is an inductor L0 dmu_k in parallel
with a resistor L0 dmu_k / tau_k, so the winding becomes a series chain of parallel R-L
sections plus L0 mu_inf: passive, right at DC (L0 mu at low frequency), in transient and in AC,
and within the fit's stated error up to ``f_max``.

Data: Fair-Rite "43-Material-publish.csv" (Feb-20; HP4284A / E4991A on toroids) and
"67-Material_publish.csv" (Dec-15), fair-rite.com material pages, read 2026-12-04; points
thinned to about 12 % frequency steps. Above about 300 MHz the 43 curve's mu' turns negative
(the test toroid's dimensional resonance), so fits stop below that.

Iron-powder cores (Micrometals mixes -2, -6, -10 ...) have a nearly flat permeability through
HF; they are wound with :class:`quirket.parts.coils.ToroidCoil` and their AL alone.

Model note: vault/Shared/Models/Ferrite cores.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# (Hz, mu', mu'') -----------------------------------------------------------------------------
FAIR_RITE_43 = (
    (1e4, 816.04, 10.113), (1e5, 809.44, 7.7704), (3e5, 808.55, 13.125), (5e5, 812.48, 18.863),
    (7e5, 830.0, 26.0), (9e5, 840.0, 39.758), (1.0408e6, 855.39, 52.243),
    (1.1737e6, 868.84, 63.774), (1.3234e6, 884.08, 82.102), (1.4923e6, 899.45, 109.89),
    (1.6827e6, 910.02, 150.2), (1.8974e6, 910.02, 199.66), (2.1396e6, 894.75, 254.52),
    (2.4126e6, 864.83, 308.01), (2.7204e6, 820.96, 355.44), (3.0676e6, 767.54, 392.89),
    (3.459e6, 708.02, 417.68), (3.9004e6, 647.3, 431.55), (4.3981e6, 588.3, 435.31),
    (4.9593e6, 533.25, 431.93), (5.5922e6, 482.19, 423.1), (6.3058e6, 435.86, 409.98),
    (7.1104e6, 394.0, 394.37), (8.0177e6, 356.39, 376.77), (9.0408e6, 322.74, 358.56),
    (1.0194e7, 292.6, 340.03), (1.1495e7, 265.62, 321.79), (1.2962e7, 241.28, 304.14),
    (1.4616e7, 219.29, 287.06), (1.6481e7, 199.13, 271.0), (1.8584e7, 180.69, 255.83),
    (2.0956e7, 163.42, 241.53), (2.363e7, 147.18, 228.02), (2.6645e7, 131.7, 215.03),
    (3.0045e7, 117.12, 202.49), (3.3879e7, 103.39, 190.08), (3.8202e7, 90.664, 178.03),
    (4.3077e7, 78.929, 166.22), (4.8574e7, 68.111, 154.81), (5.4772e7, 58.164, 143.68),
    (6.1761e7, 49.046, 132.83), (6.9642e7, 40.864, 122.31), (7.8529e7, 33.604, 112.05),
    (8.855e7, 27.26, 102.2), (9.9849e7, 21.832, 92.81), (1.1259e8, 17.249, 83.927),
    (1.2696e8, 13.472, 75.648), (1.4316e8, 10.364, 68.02), (1.6143e8, 7.8266, 61.033),
    (1.8202e8, 5.7528, 54.676), (2.0525e8, 4.0763, 48.935), (2.3144e8, 2.6954, 43.748),
    (2.6098e8, 1.5871, 39.09), (2.9428e8, 0.67158, 34.903),
)
FAIR_RITE_67 = (
    (1e6, 38.16, 0.47), (1.13e6, 38.16, 0.46), (1.27e6, 38.12, 0.43), (1.43e6, 38.13, 0.4),
    (1.62e6, 38.12, 0.38), (1.82e6, 38.09, 0.36), (2.06e6, 38.08, 0.34), (2.32e6, 38.07, 0.33),
    (2.61e6, 38.07, 0.31), (2.95e6, 38.05, 0.29), (3.32e6, 38.04, 0.28), (3.75e6, 38.03, 0.28),
    (4.23e6, 38.02, 0.27), (4.76e6, 38.01, 0.26), (5.37e6, 38.01, 0.26), (6.06e6, 38.02, 0.24),
    (6.83e6, 38.01, 0.23), (7.7e6, 38.03, 0.22), (8.69e6, 38.05, 0.22), (9.79e6, 38.09, 0.21),
    (1.1e7, 38.14, 0.21), (1.25e7, 38.2, 0.2), (1.46e7, 38.31, 0.2), (1.65e7, 38.42, 0.19),
    (1.86e7, 38.57, 0.2), (2.1e7, 38.78, 0.2), (2.36e7, 39.03, 0.21), (2.66e7, 39.37, 0.22),
    (3.0e7, 39.83, 0.23), (3.39e7, 40.41, 0.24), (3.82e7, 41.19, 0.25), (4.43e7, 41.56, 0.31),
    (5.14e7, 42.66, 0.37), (5.77e7, 43.99, 0.48), (6.65e7, 46.59, 0.8), (7.49e7, 50.65, 1.83),
    (8.65e7, 58.48, 9.77), (9.74e7, 55.77, 23.05), (1.12e8, 44.77, 29.59),
    (1.27e8, 37.55, 30.07), (1.46e8, 31.5, 29.22), (1.64e8, 27.71, 28.29),
    (1.84e8, 24.75, 27.39), (2.14e8, 21.16, 26.21), (2.48e8, 18.15, 25.17),
)


@dataclass
class Material:
    """A core material: its initial permeability and measured complex permeability."""

    name: str
    mu_i: float
    table: tuple
    source: str
    _fits: dict = field(default_factory=dict, repr=False)

    def mu(self, f) -> np.ndarray:
        """mu' - j mu'' at ``f`` (Hz), interpolated on log frequency (clamped at the ends)."""
        t = np.asarray(self.table, float)
        lf = np.log(np.maximum(np.asarray(f, float), 1.0))
        return (np.interp(lf, np.log(t[:, 0]), t[:, 1])
                - 1j * np.interp(lf, np.log(t[:, 0]), t[:, 2]))

    def fit(self, f_max: float, f_min: float | None = None, per_decade: int = 8):
        """(mu_inf, [(dmu_k, f_k, zeta_k)], worst relative error of mu) between f_min and f_max:
        mu(s) = mu_inf + sum dmu_k / (1 + 2 zeta_k s / w_k + (s / w_k)^2), w_k = 2 pi f_k;
        zeta_k None is a first-order (relaxation) term dmu_k / (1 + s / w_k)."""
        key = (float(f_max), f_min, per_decade)
        if key in self._fits:
            return self._fits[key]
        from scipy.optimize import nnls

        t = np.asarray(self.table, float)
        lo = float(f_min or t[0, 0])
        sel = (t[:, 0] >= lo) & (t[:, 0] <= f_max)
        if np.count_nonzero(sel) < 3:
            raise ValueError(f"{self.name}: no data between {lo:g} and {f_max:g} Hz")
        n_dec = math.log10(f_max / lo)
        # fit on a dense grid between the table's points, so a sharp term cannot ring between them
        f = np.logspace(math.log10(lo), math.log10(f_max), round(n_dec * 40) + 1)
        mu = self.mu(f)
        fk = np.logspace(math.log10(lo) - 1, math.log10(f_max) + 1,
                         round((n_dec + 2) * per_decade) + 1)
        # second-order (resonant) terms only where the table has data to pin their peak
        shapes = [(fx, z) for fx in fk for z in (None, *ZETAS) if z is None or lo <= fx <= 3 * f_max]
        s = 2j * math.pi * f
        basis = np.column_stack([np.ones_like(s)] + [_term(s, fx, z) for fx, z in shapes])
        w = 1 / np.abs(mu)  # relative error
        a = np.vstack([np.real(basis) * w[:, None], np.imag(basis) * w[:, None]])
        b = np.concatenate([np.real(mu) * w, np.imag(mu) * w])
        def solve(keep):
            cols = [0, *(1 + k for k in keep)]
            c, _ = nnls(a[:, cols], b, maxiter=5000)
            full = np.zeros(basis.shape[1])
            full[cols] = c
            return full, float(np.max(np.abs(basis @ full - mu) / np.abs(mu)))

        coef, err0 = solve(range(len(shapes)))
        # prune: drop the weakest term while the worst error stays within 20 % (and 0.5 %) of
        # the full fit's, so the network has few sections and no extreme element values
        keep = [k for k in range(len(shapes)) if coef[1 + k] > 0]
        limit = max(1.2 * err0, err0 + 0.005)
        while len(keep) > 1:
            size = [coef[1 + k] * np.max(np.abs(basis[:, 1 + k])) for k in keep]
            trial = [k for k in keep if k != keep[int(np.argmin(size))]]
            c2, e2 = solve(trial)
            if e2 > limit:
                break
            coef, keep = c2, [k for k in trial if c2[1 + k] > 0]
        terms = [(float(coef[1 + k]), float(shapes[k][0]), shapes[k][1]) for k in keep]
        err = float(np.max(np.abs(basis @ coef - mu) / np.abs(mu)))
        out = (float(coef[0]), terms, err)
        self._fits[key] = out
        return out

    def mu_fit(self, f, f_max: float) -> np.ndarray:
        """The fitted mu(f) (what the circuit sees)."""
        mu_inf, terms, _ = self.fit(f_max)
        s = 2j * math.pi * np.asarray(f, float)
        return mu_inf + sum(d * _term(s, fx, z) for d, fx, z in terms)


ZETAS = (0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 0.7)  # damping of the second-order terms on offer to the fit


def _term(s, fx, zeta):
    x = s / (2 * math.pi * fx)
    return 1 / (1 + x) if zeta is None else 1 / (1 + 2 * zeta * x + x * x)


MATERIALS = {
    "fair-rite 43": Material("Fair-Rite 43", 800.0, FAIR_RITE_43,
                             "Fair-Rite 43-Material-publish.csv (Feb-20); mu_i 800 (43 data sheet)"),
    "fair-rite 67": Material("Fair-Rite 67", 40.0, FAIR_RITE_67,
                             "Fair-Rite 67-Material_publish.csv (Dec-15); mu_i 40 (67 data sheet)"),
}


def material(name: str) -> Material:
    key = " ".join(str(name).lower().replace("_", " ").split())
    for k, m in MATERIALS.items():
        if key in (k, k.split()[-1], m.name.lower()):
            return m
    raise ValueError(f"unknown core material {name!r} (known: {', '.join(MATERIALS)})")


def winding(b, a, k, l0: float, mat: Material, f_max: float, name: str):
    """Stamp a winding of ``l0`` (its inductance with mu = 1) on ``mat`` between nets a and k:
    a series chain of one section per fitted term (parallel L-R for a relaxation, parallel
    L-R-C for a second-order term: Z = s L / (1 + s L / R + s^2 L C)) and L0 mu_inf."""
    mu_inf, terms, _ = mat.fit(f_max)
    parts = [t for t in terms] + ([("inf",)] if mu_inf > 0 else [])
    nodes = [a] + [b.node(f"{name}_w{i}") for i in range(len(parts) - 1)] + [k]
    pre = f"{b.block.name}.{name}"
    for i, t in enumerate(parts):
        n1, n2 = nodes[i], nodes[i + 1]
        if t[0] == "inf":
            b.inductor(n1, n2, l0 * mu_inf, name=f"{pre}_Linf")
            continue
        d, fx, zeta = t
        w0, ind = 2 * math.pi * fx, l0 * d
        b.inductor(n1, n2, ind, name=f"{pre}_L{i}")
        b.resistor(n1, n2, ind * w0 / (2 * zeta) if zeta else ind * w0, name=f"{pre}_R{i}")
        if zeta:
            b.capacitor(n1, n2, 1 / (w0 * w0 * ind), name=f"{pre}_C{i}")
    return nodes
