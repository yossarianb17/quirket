"""N-port networks in the frequency domain: S, Z, Y and ABCD parameters.

Decision: vault/Milestones/M6-rf/Decisions/RF - network core.md.

Conventions
-----------
* ``s`` has shape ``(n_freq, n_ports, n_ports)``; ``f`` is in Hz.
* Reference impedances ``z0`` are real and positive, one per port, constant over frequency.
  With real references the power-wave and pseudo-wave definitions coincide:
  ``a = (v + z0 i) / (2 sqrt(z0))``, ``b = (v - z0 i) / (2 sqrt(z0))``, ``i`` flowing into the port.
* Two-port ABCD: ``[v1, i1] = [[A, B], [C, D]] [v2, -i2]`` (``-i2`` flows out of port 2).

Complex reference impedances are out of scope until a part needs them (stage A decision).
"""

from __future__ import annotations

import numpy as np


def _as_z0(z0, n: int) -> np.ndarray:
    z = np.broadcast_to(np.asarray(z0, dtype=float), (n,)).copy()
    if np.any(z <= 0) or not np.all(np.isfinite(z)):
        raise ValueError("reference impedances must be real, finite and > 0")
    return z


def _eye(s):
    return np.broadcast_to(np.eye(s.shape[-1]), s.shape)


# conversions -------------------------------------------------------------------------------------
def s2z(s, z0=50.0):
    """Z = sqrt(Zr) (I + S)(I - S)^-1 sqrt(Zr)."""
    s = np.asarray(s, dtype=complex)
    r = np.sqrt(_as_z0(z0, s.shape[-1]))
    i = _eye(s)
    m = np.linalg.solve(np.swapaxes(i - s, -1, -2), np.swapaxes(i + s, -1, -2))
    return r[:, None] * np.swapaxes(m, -1, -2) * r[None, :]


def s2y(s, z0=50.0):
    """Y = sqrt(Yr) (I - S)(I + S)^-1 sqrt(Yr), sqrt(Yr) = 1/sqrt(Zr)."""
    s = np.asarray(s, dtype=complex)
    g = 1.0 / np.sqrt(_as_z0(z0, s.shape[-1]))
    i = _eye(s)
    m = np.linalg.solve(np.swapaxes(i + s, -1, -2), np.swapaxes(i - s, -1, -2))
    return g[:, None] * np.swapaxes(m, -1, -2) * g[None, :]


def z2s(z, z0=50.0):
    """S = (Zn - I)(Zn + I)^-1 with Zn = sqrt(Yr) Z sqrt(Yr)."""
    z = np.asarray(z, dtype=complex)
    g = 1.0 / np.sqrt(_as_z0(z0, z.shape[-1]))
    zn = g[:, None] * z * g[None, :]
    i = _eye(zn)
    m = np.linalg.solve(np.swapaxes(zn + i, -1, -2), np.swapaxes(zn - i, -1, -2))
    return np.swapaxes(m, -1, -2)


def y2s(y, z0=50.0):
    """S = (I - Yn)(I + Yn)^-1 with Yn = sqrt(Zr) Y sqrt(Zr)."""
    y = np.asarray(y, dtype=complex)
    r = np.sqrt(_as_z0(z0, y.shape[-1]))
    yn = r[:, None] * y * r[None, :]
    i = _eye(yn)
    m = np.linalg.solve(np.swapaxes(i + yn, -1, -2), np.swapaxes(i - yn, -1, -2))
    return np.swapaxes(m, -1, -2)


def z2y(z):
    return np.linalg.inv(np.asarray(z, dtype=complex))


def y2z(y):
    return np.linalg.inv(np.asarray(y, dtype=complex))


def s2abcd(s, z0=50.0):
    """Two-port S to ABCD (real reference impedances z01, z02)."""
    s = np.asarray(s, dtype=complex)
    if s.shape[-1] != 2:
        raise ValueError("ABCD needs a two-port")
    z1, z2 = _as_z0(z0, 2)
    s11, s12, s21, s22 = s[..., 0, 0], s[..., 0, 1], s[..., 1, 0], s[..., 1, 1]
    d = 2.0 * s21
    out = np.empty(s.shape, dtype=complex)
    out[..., 0, 0] = ((1 + s11) * (1 - s22) + s12 * s21) / d * np.sqrt(z1 / z2)
    out[..., 0, 1] = ((1 + s11) * (1 + s22) - s12 * s21) / d * np.sqrt(z1 * z2)
    out[..., 1, 0] = ((1 - s11) * (1 - s22) - s12 * s21) / d / np.sqrt(z1 * z2)
    out[..., 1, 1] = ((1 - s11) * (1 + s22) + s12 * s21) / d * np.sqrt(z2 / z1)
    return out


def abcd2s(abcd, z0=50.0):
    """Two-port ABCD to S (real reference impedances z01, z02)."""
    t = np.asarray(abcd, dtype=complex)
    z1, z2 = _as_z0(z0, 2)
    a, b, c, d = t[..., 0, 0], t[..., 0, 1], t[..., 1, 0], t[..., 1, 1]
    den = a * z2 + b + c * z1 * z2 + d * z1
    out = np.empty(t.shape, dtype=complex)
    out[..., 0, 0] = (a * z2 + b - c * z1 * z2 - d * z1) / den
    out[..., 0, 1] = 2 * (a * d - b * c) * np.sqrt(z1 * z2) / den
    out[..., 1, 0] = 2 * np.sqrt(z1 * z2) / den
    out[..., 1, 1] = (-a * z2 + b - c * z1 * z2 + d * z1) / den
    return out


def renormalize_s(s, z_old, z_new):
    """Change real reference impedances: S' = K (S - G)(I - G S)^-1 K^-1.

    ``G = diag((z_new - z_old) / (z_new + z_old))``, ``K = diag((z_old + z_new) / (2 sqrt(z_old
    z_new)))``. Works where Z or Y would be singular (shorts, opens, lossless resonances).
    """
    s = np.asarray(s, dtype=complex)
    n = s.shape[-1]
    zo, zn = _as_z0(z_old, n), _as_z0(z_new, n)
    g = (zn - zo) / (zn + zo)
    k = (zo + zn) / (2.0 * np.sqrt(zo * zn))
    i = _eye(s)
    num = s - np.diag(g)
    den = i - g[:, None] * s
    m = np.swapaxes(np.linalg.solve(np.swapaxes(den, -1, -2), np.swapaxes(num, -1, -2)), -1, -2)
    return k[:, None] * m / k[None, :]


# Network -----------------------------------------------------------------------------------------
OUTSIDE = ("error", "hold")
"""What a network does when it is asked for S outside its data (:attr:`Network.outside`)."""


class Network:
    """S-parameters of an N-port over frequency, with real reference impedances per port.

    :attr:`outside` says what :meth:`interp` does at a frequency outside the data: ``"error"``
    (the default) raises; ``"hold"`` gives the edge point's S there and records the span it was
    asked for in :attr:`held_span`, so an analysis can flag what depends on it (a project sets
    it with ``[rf] outside`` or per part in ``[blocks]``).
    """

    outside = "error"
    held_span: tuple[float, float] | None = None

    def __init__(self, f, s, z0=50.0, name: str = "", comments: str = "", data_range=None):
        f = np.asarray(f, dtype=float).ravel()
        s = np.asarray(s, dtype=complex)
        if s.ndim == 1:
            s = s[:, None, None]
        if s.ndim != 3 or s.shape[0] != f.size or s.shape[1] != s.shape[2]:
            raise ValueError(f"s must have shape (n_freq, n, n); got {s.shape} for {f.size} points")
        if f.size > 1 and np.any(np.diff(f) <= 0):
            raise ValueError("frequencies must be strictly increasing")
        self.f, self.s = f, s
        self.z0 = _as_z0(z0, s.shape[1])
        self.name, self.comments = name, comments
        # where the S-parameters are measured or computed data (an extension past it is not)
        self.data_range = (float(f[0]), float(f[-1])) if data_range is None else (
            float(data_range[0]), float(data_range[1]))

    def in_data(self, f) -> np.ndarray:
        """True where ``f`` lies inside :attr:`data_range`."""
        f = np.asarray(f, dtype=float)
        lo, hi = self.data_range
        tol = 1e-9 * max(abs(hi), 1.0)
        return (f >= lo - tol) & (f <= hi + tol)

    def extended(self, f_lo: float | None = None, f_hi: float | None = None) -> Network:
        """The same network defined down to ``f_lo`` and up to ``f_hi`` by holding the edge
        points. :attr:`data_range` stays the measured range, so analyses can flag results
        that depend on the held part (``Circuit.sparams(..., unknown_tol_db=...)``)."""
        f, s = self.f, self.s
        if f_lo is not None and f_lo < f[0]:
            f, s = np.concatenate([[f_lo], f]), np.concatenate([s[:1], s], axis=0)
        if f_hi is not None and f_hi > f[-1]:
            f, s = np.concatenate([f, [f_hi]]), np.concatenate([s, s[-1:]], axis=0)
        return Network(f, s, self.z0, self.name, self.comments, data_range=self.data_range)

    # construction ---------------------------------------------------------------------------
    @classmethod
    def from_z(cls, f, z, z0=50.0, **kw):
        return cls(f, z2s(z, z0), z0, **kw)

    @classmethod
    def from_y(cls, f, y, z0=50.0, **kw):
        return cls(f, y2s(y, z0), z0, **kw)

    @classmethod
    def from_abcd(cls, f, abcd, z0=50.0, **kw):
        return cls(f, abcd2s(abcd, z0), z0, **kw)

    # views ------------------------------------------------------------------------------------
    @property
    def n_ports(self) -> int:
        return self.s.shape[1]

    @property
    def z(self):
        return s2z(self.s, self.z0)

    @property
    def y(self):
        return s2y(self.s, self.z0)

    @property
    def abcd(self):
        return s2abcd(self.s, self.z0)

    def s_db(self, i: int, j: int):
        """|S_ij| in dB; ``i``, ``j`` count from 1 as on a datasheet."""
        return 20.0 * np.log10(np.abs(self.s[:, i - 1, j - 1]))

    def s_deg(self, i: int, j: int):
        return np.degrees(np.angle(self.s[:, i - 1, j - 1]))

    # operations -------------------------------------------------------------------------------
    def renormalized(self, z0) -> Network:
        z_new = _as_z0(z0, self.n_ports)
        return Network(self.f, renormalize_s(self.s, self.z0, z_new), z_new, self.name,
                       self.comments, data_range=self.data_range)

    def interp(self, f, kind: str = "linear", outside: str | None = None) -> Network:
        """Resample by interpolating real and imaginary parts. No extrapolation: outside the
        data it raises, or with ``outside`` (default :attr:`outside`) ``"hold"`` holds the edge
        points there and widens :attr:`held_span`."""
        f = np.atleast_1d(np.asarray(f, dtype=float))
        lo, hi = self.f[0], self.f[-1]
        tol = 1e-9 * max(abs(hi), 1.0)
        out = (f < lo - tol) | (f > hi + tol)
        if np.any(out):
            how = self.outside if outside is None else outside
            if how not in OUTSIDE:
                raise ValueError(f"outside = {how!r}: give one of {', '.join(OUTSIDE)}")
            if how == "error":
                raise ValueError(
                    f"{self.name or 'network'}: frequencies outside {lo:g}..{hi:g} Hz (asked "
                    f"for {f[out].min():g} to {f[out].max():g} Hz). To hold the edge values "
                    f"there and flag what depends on them, set outside = \"hold\" ([rf] in "
                    f"quirket.toml, the part's [blocks] entry, or Network.outside)")
            span = (float(f[out].min()), float(f[out].max()))
            old = self.held_span
            self.held_span = span if old is None else (min(old[0], span[0]), max(old[1], span[1]))
        if kind != "linear":
            raise ValueError("only linear interpolation is implemented")
        fc = np.clip(f, lo, hi)
        n = self.n_ports
        flat = self.s.reshape(self.f.size, n * n)
        out = np.empty((fc.size, n * n), dtype=complex)
        for k in range(n * n):
            out[:, k] = (np.interp(fc, self.f, flat[:, k].real)
                         + 1j * np.interp(fc, self.f, flat[:, k].imag))
        return Network(f, out.reshape(fc.size, n, n), self.z0, self.name, self.comments,
                       data_range=self.data_range)

    def cascade(self, other: Network) -> Network:
        """Port 2 of self to port 1 of other (two-ports on the same frequencies)."""
        if self.n_ports != 2 or other.n_ports != 2:
            raise ValueError("cascade needs two-ports")
        if self.f.shape != other.f.shape or not np.allclose(self.f, other.f, rtol=1e-12):
            raise ValueError("cascade needs the same frequency points")
        if abs(self.z0[1] - other.z0[0]) > 1e-12 * self.z0[1]:
            other = other.renormalized([self.z0[1], other.z0[1]])
        t = self.abcd @ other.abcd
        z0 = [self.z0[0], other.z0[1]]
        rng = (max(self.data_range[0], other.data_range[0]),
               min(self.data_range[1], other.data_range[1]))
        return Network(self.f, abcd2s(t, z0), z0, f"{self.name}*{other.name}", data_range=rng)

    __matmul__ = cascade

    def is_reciprocal(self, tol=1e-9) -> bool:
        return bool(np.max(np.abs(self.s - np.swapaxes(self.s, 1, 2))) <= tol)

    def passivity(self):
        """Largest singular value of S per frequency (<= 1 for a passive network)."""
        return np.linalg.svd(self.s, compute_uv=False)[:, 0]

    def __repr__(self):
        return (f"<Network {self.name!r}: {self.n_ports}-port, {self.f.size} points "
                f"{self.f[0]:g}..{self.f[-1]:g} Hz>")
