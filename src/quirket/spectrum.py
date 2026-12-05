"""Spectra of a run, and the checks a transmitter or any emitter is held to: channel power,
adjacent-channel leakage (ACLR) and spectral emission masks.

``spectrum(x, ...)`` takes a transient waveform (a Waveform, resampled to an even step), a
complex envelope (an RF run's ``phasor``, with its times and the carrier as ``center``) or
plain samples with ``fs``, and gives a :class:`Spectrum`: power spectral density in W/Hz into
``z`` (Welch average, Blackman-Harris window by default; ``rbw`` sets the resolution bandwidth).
A real waveform gives the one-sided spectrum, a complex envelope both sides of its carrier.
Band powers count a bin by the part of it inside the band, so they add up: the whole span is
the signal's mean power (Parseval). For a tone's absolute level use ``window="flattop"``
(Blackman-Harris reads a tone between bins up to 0.8 dB low; band and channel powers are
not affected).

The checks (each a report with ``passed``, ``summary()``, ``rows()``, ``curves()``, shown in a
project test with ``t.report(name, report)``)::

    sp = spectrum(board.v("PA_OUT"), z=50, rbw=10e3, start=2e-6)
    aclr(sp, carrier=10.7e6, channel_bw=3.84e6, offsets=[5e6, 10e6], limit_dbc=[-45, -50])
    mask(sp, [(2.5e6, -30), (5e6, -45), (12.5e6, -60)], carrier=10.7e6, channel_bw=3.84e6,
         rbw=100e3)                  # levels in dBc per 100 kHz, linear between the points

ACLR is the power in each adjacent channel (``adjacent_bw``, default the channel's width) at
each offset, either side, over the power in the main channel, in dBc. A mask's levels are
relative to the main channel's power (``ref="dbc"``) or absolute (``ref="dbm"``), each read
as the power in ``rbw`` around every frequency the spectrum holds (make the spectrum at that
``rbw`` or finer: :meth:`Spectrum.in_bandwidth`); offsets count either side
of the carrier (``symmetric``) or are signed. Points outside the mask's span are not checked.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Noise - ACLR and masks.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np


def _db(p_w):
    return 10.0 * np.log10(np.maximum(np.asarray(p_w, dtype=float), 1e-300) / 1e-3)


@dataclass
class Spectrum:
    """Power spectral density ``psd`` (W/Hz) at bin centres ``f`` (Hz, evenly spaced)."""

    f: np.ndarray
    psd: np.ndarray
    rbw: float  # resolution bandwidth: the window's noise bandwidth (Hz)
    z: float = 50.0
    two_sided: bool = False

    @property
    def df(self) -> float:
        return float(self.f[1] - self.f[0]) if self.f.size > 1 else self.rbw

    def _cum(self):
        """Cumulative power at the bin edges."""
        edges = np.concatenate([self.f - self.df / 2, [self.f[-1] + self.df / 2]])
        widths = np.diff(edges)
        return edges, np.concatenate([[0.0], np.cumsum(self.psd * widths)])

    def band_power(self, f1, f2):
        """Power (W) between ``f1`` and ``f2`` (arrays broadcast): bins count by the part of
        their width inside the band (the PSD is flat across a bin)."""
        edges, cum = self._cum()
        lo = np.interp(np.asarray(f1, dtype=float), edges, cum)
        hi = np.interp(np.asarray(f2, dtype=float), edges, cum)
        out = hi - lo
        return float(out) if np.ndim(out) == 0 else out

    def band_dbm(self, f1, f2):
        return _db(self.band_power(f1, f2)) if np.ndim(f1) else float(_db(self.band_power(f1, f2)))

    @property
    def total(self) -> float:
        """The whole span's power (W)."""
        return float(self._cum()[1][-1])

    def in_bandwidth(self, bw: float) -> np.ndarray:
        """Power (dBm) in ``bw`` centred on every bin: what a spectrum analyser shows at that
        resolution bandwidth. At the spectrum's own ``rbw`` (or below) the window is the
        analyser's filter: PSD x rbw, a tone's full power at its peak and noise in the noise
        bandwidth. Wider, the power in ``bw`` around each bin (a channel-power reading)."""
        if bw <= 1.5 * self.rbw:
            return _db(self.psd * self.rbw)
        return _db(self.band_power(self.f - bw / 2, self.f + bw / 2))

    def dbm_per_hz(self) -> np.ndarray:
        return _db(self.psd)


def _enbw(window: str, n: int) -> float:
    from scipy.signal import get_window

    w = get_window(window, n)
    return float(n * np.sum(w**2) / np.sum(w) ** 2)  # bins


def spectrum(x, t=None, fs: float | None = None, z: float = 50.0, center: float = 0.0,
             rbw: float | None = None, window: str = "blackmanharris",
             nperseg: int | None = None, start: float | None = None,
             stop: float | None = None) -> Spectrum:
    """Spectrum of ``x`` (module notes): a Waveform (``.t``, ``.y``), a complex envelope with
    its times ``t`` (peak phasor volts; ``center`` its carrier), or samples at ``fs``.
    ``start`` / ``stop`` (s) keep part of the run (skip start-up). ``rbw`` (Hz) sets the
    segment length; ``nperseg`` sets it directly; by default eight segments, half overlapped."""
    from scipy.signal import welch

    if hasattr(x, "t") and hasattr(x, "y"):
        t, x = np.asarray(x.t, dtype=float), np.asarray(x.y)
    x = np.asarray(x)
    cplx = np.iscomplexobj(x)
    if t is not None:
        t = np.asarray(t, dtype=float)
        keep = np.ones(t.size, bool)
        if start is not None:
            keep &= t >= start
        if stop is not None:
            keep &= t <= stop
        t, x = t[keep], x[keep]
        if t.size < 16:
            raise ValueError("spectrum: fewer than 16 points in the span")
        steps = np.diff(t)
        dt = 1.0 / fs if fs else float(np.min(steps[steps > 0]))
        if fs is None and np.ptp(steps) > 1e-6 * dt:  # an adaptive step: resample evenly
            dt = float(np.median(steps))
            dt = min(dt, float(np.percentile(steps, 10)))
        n = math.floor((t[-1] - t[0]) / dt) + 1
        tu = t[0] + dt * np.arange(n)
        if cplx:
            x = np.interp(tu, t, x.real) + 1j * np.interp(tu, t, x.imag)
        else:
            x = np.interp(tu, t, x)
        fs = 1.0 / dt
    if not fs:
        raise ValueError("spectrum: give the times t or the sample rate fs")
    if nperseg is None:
        if rbw is not None:  # the window's noise bandwidth in bins is nearly fixed in n
            nperseg = math.ceil(_enbw(window, 4096) * fs / rbw)
        else:
            nperseg = max(16, x.size // 4)
    nperseg = int(min(nperseg, x.size))
    f, p = welch(x, fs=fs, window=window, nperseg=nperseg, noverlap=nperseg // 2,
                 return_onesided=not cplx, scaling="density", detrend=False)
    if cplx:
        f, p = np.fft.fftshift(f), np.fft.fftshift(p)
        psd = p / (2.0 * z)
    else:
        psd = p / z
    return Spectrum(f + center, psd, _enbw(window, nperseg) * fs / nperseg, float(z), cplx)


# ACLR -------------------------------------------------------------------------------------
@dataclass
class ACLRReport:
    carrier: float
    channel_bw: float
    channel_dbm: float
    rows_: list = field(default_factory=list)  # (offset, side, dBm, dBc, limit or None)
    spectrum: Spectrum | None = None

    @property
    def worst_dbc(self) -> float:
        return max(r[3] for r in self.rows_)

    @property
    def worst_margin(self) -> float | None:
        m = [r[4] - r[3] for r in self.rows_ if r[4] is not None]
        return min(m) if m else None

    @property
    def passed(self) -> bool:
        return all(r[4] is None or r[3] <= r[4] for r in self.rows_)

    def dbc(self, offset: float, side: str = "upper") -> float:
        return next(r[3] for r in self.rows_ if r[0] == offset and r[1] == side)

    def summary(self) -> dict:
        return {"channel_power_dbm": self.channel_dbm, "worst_aclr_dbc": self.worst_dbc,
                "worst_margin_db": self.worst_margin}

    def rows(self):
        return (["offset (Hz)", "side", "adjacent (dBm)", "ACLR (dBc)", "limit (dBc)",
                 "margin (dB)"],
                [[o, s, p, d, lim, None if lim is None else lim - d]
                 for o, s, p, d, lim in self.rows_])

    def detail(self) -> str:
        return f"worst {self.worst_dbc:.1f} dBc" + (
            "" if self.worst_margin is None else f", margin {self.worst_margin:.1f} dB")

    def curves(self) -> dict:
        return _spectrum_curve(self.spectrum, {}) if self.spectrum is not None else {}


def aclr(spec: Spectrum, carrier: float, channel_bw: float, offsets,
         adjacent_bw: float | None = None, limit_dbc=None) -> ACLRReport:
    """ACLR at each of ``offsets`` (Hz from the carrier), lower and upper side (module notes).
    ``limit_dbc``: one limit for all offsets or one per offset (dBc, e.g. -45)."""
    offsets = [float(o) for o in np.atleast_1d(offsets)]
    adj = float(adjacent_bw or channel_bw)
    lims = list(np.atleast_1d(limit_dbc)) if limit_dbc is not None else [None]
    if len(lims) == 1:
        lims = lims * len(offsets)
    if len(lims) != len(offsets):
        raise ValueError("aclr: give one limit, or one per offset")
    p_main = spec.band_power(carrier - channel_bw / 2, carrier + channel_bw / 2)
    if p_main <= 0:
        raise ValueError("aclr: no power in the main channel")
    rows = []
    for o, lim in zip(offsets, lims, strict=True):
        for side, sgn in (("lower", -1), ("upper", 1)):
            fc = carrier + sgn * o
            lo, hi = fc - adj / 2, fc + adj / 2
            if lo < spec.f[0] - spec.df / 2 or hi > spec.f[-1] + spec.df / 2:
                raise ValueError(f"aclr: the {side} channel at {o:g} Hz is outside the spectrum")
            p = spec.band_power(lo, hi)
            rows.append((o, side, float(_db(p)), float(10 * math.log10(max(p, 1e-300) / p_main)),
                         None if lim is None else float(lim)))
    return ACLRReport(float(carrier), float(channel_bw), float(_db(p_main)), rows, spec)


# masks ------------------------------------------------------------------------------------
@dataclass
class MaskReport:
    f: np.ndarray  # checked frequencies
    level: np.ndarray  # measured, in the mask's unit (dBc or dBm) per rbw
    limit: np.ndarray
    ref: str
    rbw: float
    spectrum: Spectrum | None = None
    carrier: float = 0.0

    @property
    def margin(self) -> np.ndarray:
        return self.limit - self.level

    @property
    def worst_margin(self) -> float:
        return float(np.min(self.margin)) if self.f.size else math.inf

    @property
    def f_worst(self) -> float:
        return float(self.f[int(np.argmin(self.margin))]) if self.f.size else math.nan

    @property
    def violations(self) -> list[tuple[float, float, float]]:
        """(f, level, limit) where the level is above the mask, merged into one entry per
        contiguous run (its worst point)."""
        bad = self.margin < 0
        step = 1.5 * float(np.min(np.diff(self.f))) if self.f.size > 1 else 0.0
        out, k = [], 0
        while k < bad.size:
            if bad[k]:
                j = k
                while j + 1 < bad.size and bad[j + 1] and self.f[j + 1] - self.f[j] <= step:
                    j += 1
                w = k + int(np.argmin(self.margin[k:j + 1]))
                out.append((float(self.f[w]), float(self.level[w]), float(self.limit[w])))
                k = j + 1
            else:
                k += 1
        return out

    @property
    def passed(self) -> bool:
        return self.worst_margin >= 0

    def summary(self) -> dict:
        return {"worst_margin_db": self.worst_margin, "f_worst_hz": self.f_worst,
                "violations": len(self.violations), "rbw_hz": self.rbw}

    def rows(self):
        return (["f (Hz)", f"level ({self.ref})", f"limit ({self.ref})", "over by (dB)"],
                [[f, lv, lim, lv - lim] for f, lv, lim in self.violations])

    def detail(self) -> str:
        return f"worst margin {self.worst_margin:.1f} dB at {self.f_worst:.6g} Hz"

    def curves(self) -> dict:
        return {"Spectrum and mask": {
            "series": {f"level ({self.ref} / {self.rbw:g} Hz)": (self.f, self.level),
                       "mask": (self.f, self.limit)},
            "x": "frequency (Hz)", "y": self.ref}}


def mask(spec: Spectrum, points, carrier: float = 0.0, ref: str = "dbc",
         channel_bw: float | None = None, rbw: float | None = None,
         symmetric: bool = True) -> MaskReport:
    """Check ``spec`` against a mask of (offset Hz, level) breakpoints (module notes)."""
    if ref not in ("dbc", "dbm"):
        raise ValueError("mask: ref is 'dbc' or 'dbm'")
    pts = sorted((float(a), float(b)) for a, b in points)
    if len(pts) < 2:
        raise ValueError("mask: give two or more (offset, level) points")
    rbw = float(rbw or spec.rbw)
    level = spec.in_bandwidth(rbw)
    if ref == "dbc":
        if channel_bw is None:
            raise ValueError("mask: a dBc mask needs channel_bw (the reference power's band)")
        level = level - float(_db(spec.band_power(carrier - channel_bw / 2,
                                                   carrier + channel_bw / 2)))
    off = spec.f - carrier
    key = np.abs(off) if symmetric else off
    xs = np.array([a for a, _ in pts])
    inside = (key >= xs[0]) & (key <= xs[-1])
    limit = np.interp(key[inside], xs, [b for _, b in pts])
    return MaskReport(spec.f[inside], level[inside], limit, ref, rbw, spec, float(carrier))


def _spectrum_curve(spec: Spectrum, extra: dict) -> dict:
    return {"Spectrum": {"series": {f"dBm / {spec.rbw:.3g} Hz": (spec.f, spec.in_bandwidth(spec.rbw)),
                                    **extra}, "x": "frequency (Hz)", "y": "dBm"}}
