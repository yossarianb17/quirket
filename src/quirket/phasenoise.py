"""Phase noise and jitter: oscillator and clock profiles, integrated jitter, PLL shaping,
reciprocal mixing, the jitter limit of an ADC, and jitter measured on a run's clock.

A profile is single-sideband phase noise L(f) in dBc/Hz against the offset f from the carrier,
as data sheets give it::

    from quirket.phasenoise import PhaseNoise
    xo = PhaseNoise([(10, -90), (100, -120), (1e3, -140), (10e3, -150), (1e6, -155)], f0=100e6)
    xo.jitter(12e3, 20e6)            # s rms over the usual 12 kHz .. 20 MHz band
    xo.scaled(24)                    # the same oscillator multiplied by 24 (+27.6 dB)

Between points L(f) is a straight line in dB against log f (a power law, as the slopes of an
oscillator are), so integrals are exact sums of power-law pieces. Below the first point the first
slope continues; above the last point the level stays at the last point (the noise floor).
``PhaseNoise.leeson(...)`` builds a profile from Leeson's model; ``pll(ref, vco, ...)`` shapes a
reference and a VCO by a second-order type-2 loop. Integrated phase is ``2 * integral of L``
(both sidebands), jitter is that phase over ``2 pi f0``.

On a run: :func:`measure_jitter` reads a clock waveform or digital trace, fits the ideal edge
grid, and gives the time interval error (TIE) of every edge, rms / peak-to-peak TIE, period and
cycle-to-cycle jitter and the phase noise the TIE implies (up to half the edge rate). A bench
clock takes ``jitter`` (s rms, white) or ``phase_noise`` (points as above) so a sampled signal,
an ADC on the board say, shows the loss in the transient; :func:`tie` draws such an edge series.

Every report has ``passed``, ``summary()`` and ``curves()``, so a project test shows it with
``t.report(name, report)``.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Noise - phase noise and jitter.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

K_B = 1.380649e-23
T0 = 290.0


def _pieces(f, l_db):
    """Power-law pieces of a dB-vs-log-f table: (f_a, f_b, s_a (linear at f_a), slope b)."""
    f = np.asarray(f, dtype=float)
    s = 10.0 ** (np.asarray(l_db, dtype=float) / 10.0)
    b = np.diff(np.log(s)) / np.diff(np.log(f))
    return f[:-1], f[1:], s[:-1], b


def _power_integral(fa, s_a, b, f1, f2):
    """Integral of s_a (f / fa)^b from f1 to f2 (vectorised, f1 <= f2)."""
    e = b + 1.0
    small = np.abs(e) < 1e-9
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        gen = s_a * fa / np.where(small, 1.0, e) * ((f2 / fa) ** e - (f1 / fa) ** e)
    log = s_a * fa * np.log(f2 / f1)
    return np.where(small, log, gen)


@dataclass
class PhaseNoise:
    """Single-sideband phase noise L(f) (dBc/Hz) at offsets ``f`` (Hz) of a carrier ``f0``
    (Hz; needed for jitter). ``points``: (offset, dBc/Hz) pairs, offsets rising."""

    points: list
    f0: float | None = None
    name: str = ""
    f: np.ndarray = field(init=False, repr=False)
    l_db: np.ndarray = field(init=False, repr=False)

    def __post_init__(self):
        pts = sorted((float(a), float(b)) for a, b in self.points)
        if len(pts) < 1 or any(a <= 0 for a, _ in pts):
            raise ValueError("phase noise needs (offset > 0 Hz, dBc/Hz) points")
        if len({a for a, _ in pts}) != len(pts):
            raise ValueError("phase noise: two points at the same offset")
        if len(pts) == 1:  # a flat floor
            pts = [pts[0], (pts[0][0] * 10, pts[0][1])]
        self.points = pts
        self.f = np.array([a for a, _ in pts])
        self.l_db = np.array([b for _, b in pts])

    # the profile ---------------------------------------------------------------------------
    def __call__(self, f):
        """L(f) in dBc/Hz (the module notes say how it runs between and beyond the points)."""
        f = np.asarray(f, dtype=float)
        lf = np.log(np.maximum(f, 1e-300))
        x = np.log(self.f)
        out = np.interp(lf, x, self.l_db)
        slope0 = (self.l_db[1] - self.l_db[0]) / (x[1] - x[0])
        return np.where(f < self.f[0], self.l_db[0] + slope0 * (lf - x[0]), out)

    def _table(self, f1, f2):
        """Breakpoints covering f1..f2, with the extensions of the module notes."""
        f = list(self.f)
        l_db = list(self.l_db)
        if f1 < f[0]:
            f.insert(0, f1)
            l_db.insert(0, float(self(f1)))
        if f2 > f[-1]:
            f.append(f2)
            l_db.append(l_db[-1])
        return np.array(f), np.array(l_db)

    def integrated(self, f1: float, f2: float) -> float:
        """Integral of L(f) (linear, 1/Hz) from ``f1`` to ``f2``: the noise-to-carrier ratio in
        that band on one side of the carrier."""
        if not 0 < f1 < f2:
            raise ValueError("integrate over 0 < f1 < f2")
        return float(self.band_integrals(np.array([f1, f2]))[0])

    def band_integrals(self, edges) -> np.ndarray:
        """Integral of L(f) (linear) over each band between successive ``edges`` (Hz, rising)."""
        edges = np.asarray(edges, dtype=float)
        f, l_db = self._table(float(edges[0]), float(edges[-1]))
        fa, fb, sa, b = _pieces(f, l_db)
        lo = np.clip(edges[:-1, None], fa, fb)
        hi = np.clip(edges[1:, None], fa, fb)
        return _power_integral(fa, sa, b, lo, hi).sum(axis=1)

    def phase_rms(self, f1: float, f2: float) -> float:
        """Integrated phase noise, rad rms, over offsets f1..f2 (both sidebands)."""
        return math.sqrt(2.0 * self.integrated(f1, f2))

    def jitter(self, f1: float, f2: float, f0: float | None = None) -> float:
        """RMS jitter (s) from offsets f1..f2: phase rms over 2 pi f0."""
        f0 = self.f0 if f0 is None else f0
        if not f0:
            raise ValueError("jitter needs the carrier frequency f0")
        return self.phase_rms(f1, f2) / (2 * math.pi * float(f0))

    def scaled(self, n: float, name: str = "") -> PhaseNoise:
        """The carrier multiplied by ``n`` (a PLL's N or a multiplier; n < 1 divides): every
        level moves by 20 log10 n, and f0 by n. A divider's own floor is not modelled."""
        db = 20.0 * math.log10(float(n))
        return PhaseNoise([(a, b + db) for a, b in self.points],
                          None if self.f0 is None else self.f0 * n, name or self.name)

    def __add__(self, other: PhaseNoise) -> PhaseNoise:
        """Two independent noises on one carrier: powers add (on both tables' points and 8
        points a decade between them)."""
        lo, hi = min(self.f[0], other.f[0]), max(self.f[-1], other.f[-1])
        grid = np.unique(np.concatenate([self.f, other.f, _decades(lo, hi, 8)]))
        tot = 10 ** (self(grid) / 10) + 10 ** (other(grid) / 10)
        return PhaseNoise(list(zip(grid, 10 * np.log10(tot), strict=True)), self.f0 or other.f0)

    @classmethod
    def leeson(cls, f0: float, q: float, p_dbm: float, nf_db: float = 6.0,
               f_flicker: float = 0.0, floor: float | None = None, f_lo: float = 1.0,
               f_hi: float | None = None, per_decade: int = 8) -> PhaseNoise:
        """Leeson's model: L(f) = 10 log10( F k T / (2 Ps) (1 + (f0 / (2 Q f))^2)
        (1 + fc / f) ), with loaded ``q``, signal power ``p_dbm`` at the active device,
        noise figure ``nf_db`` and flicker corner ``f_flicker``; ``floor`` (dBc/Hz) is added
        as white noise. Sampled ``per_decade`` points a decade from ``f_lo`` to ``f_hi``
        (default f0 / 2)."""
        f_hi = f_hi or f0 / 2
        f = _decades(f_lo, f_hi, per_decade)
        ps = 1e-3 * 10 ** (p_dbm / 10)
        fnf = 10 ** (nf_db / 10)
        lin = fnf * K_B * T0 / (2 * ps) * (1 + (f0 / (2 * q * f)) ** 2) * (1 + f_flicker / f)
        if floor is not None:
            lin = lin + 10 ** (floor / 10)
        return cls(list(zip(f, 10 * np.log10(lin), strict=True)), f0, "leeson")

    # reporting ------------------------------------------------------------------------------
    def report(self, f1: float, f2: float, max_jitter: float | None = None,
               max_phase_deg: float | None = None) -> JitterBudget:
        """Integrated phase and jitter over f1..f2 against an optional limit."""
        return JitterBudget(self, float(f1), float(f2), max_jitter, max_phase_deg)

    def curves(self) -> dict:
        f = _decades(self.f[0], self.f[-1], 20)
        return {"Phase noise": {"series": {self.name or "L(f)": (f, self(f))},
                                "x": "offset (Hz)", "y": "dBc/Hz", "logx": True}}


def _decades(lo, hi, per_decade):
    n = max(2, math.ceil(per_decade * math.log10(hi / lo)) + 1)
    return np.logspace(math.log10(lo), math.log10(hi), n)


@dataclass
class JitterBudget:
    noise: PhaseNoise
    f1: float
    f2: float
    max_jitter: float | None = None
    max_phase_deg: float | None = None

    @property
    def phase_rms(self) -> float:
        return self.noise.phase_rms(self.f1, self.f2)

    @property
    def jitter(self) -> float | None:
        return self.noise.jitter(self.f1, self.f2) if self.noise.f0 else None

    @property
    def passed(self) -> bool:
        ok = True
        if self.max_jitter is not None:
            ok &= self.jitter is not None and self.jitter <= self.max_jitter
        if self.max_phase_deg is not None:
            ok &= math.degrees(self.phase_rms) <= self.max_phase_deg
        return bool(ok)

    def summary(self) -> dict:
        return {"band_hz": [self.f1, self.f2], "phase_rms_rad": self.phase_rms,
                "phase_rms_deg": math.degrees(self.phase_rms), "jitter_s": self.jitter,
                "max_jitter_s": self.max_jitter, "max_phase_deg": self.max_phase_deg}

    def curves(self) -> dict:
        return self.noise.curves()


# PLL --------------------------------------------------------------------------------------
def loop_response(f, f_n: float, zeta: float = 0.707):
    """Closed-loop H(jw) of a second-order type-2 PLL (natural frequency ``f_n``)."""
    s = 2j * np.pi * np.asarray(f, dtype=float)
    wn = 2 * np.pi * f_n
    return (2 * zeta * wn * s + wn**2) / (s**2 + 2 * zeta * wn * s + wn**2)


def pll(ref: PhaseNoise, vco: PhaseNoise, n: float, f_n: float, zeta: float = 0.707,
        pfd_floor: float | None = None, f_lo: float | None = None, f_hi: float | None = None,
        per_decade: int = 10) -> PhaseNoise:
    """Output phase noise of a PLL: the reference (times ``n``, plus an in-band floor
    ``pfd_floor`` in dBc/Hz at the output) through the low-pass |H|^2 and the free-running VCO
    through the high-pass |1 - H|^2, H the type-2 second-order loop of :func:`loop_response`."""
    f_lo = f_lo or min(ref.f[0], vco.f[0])
    f_hi = f_hi or max(ref.f[-1], vco.f[-1])
    f = _decades(f_lo, f_hi, per_decade)
    h = loop_response(f, f_n, zeta)
    inband = 10 ** (ref.scaled(n)(f) / 10)
    if pfd_floor is not None:
        inband = inband + 10 ** (pfd_floor / 10)
    out = inband * np.abs(h) ** 2 + 10 ** (vco(f) / 10) * np.abs(1 - h) ** 2
    return PhaseNoise(list(zip(f, 10 * np.log10(out), strict=True)),
                      vco.f0 or (ref.f0 * n if ref.f0 else None), "pll")


# receivers and converters ------------------------------------------------------------------
def reciprocal_mixing(lo: PhaseNoise, offset: float, bandwidth: float, blocker_dbm: float) -> float:
    """Noise (dBm) a blocker of ``blocker_dbm`` at ``offset`` from the wanted channel mixes
    into a channel ``bandwidth`` wide through the LO's phase noise: the blocker power times
    the LO noise integrated over offset +- bandwidth / 2."""
    if bandwidth <= 0 or offset <= bandwidth / 2:
        raise ValueError("reciprocal mixing needs a blocker outside the channel (offset > bw/2)")
    n = lo.integrated(offset - bandwidth / 2, offset + bandwidth / 2)
    return float(blocker_dbm + 10 * math.log10(n))


def blocker_limit(lo: PhaseNoise, offset: float, bandwidth: float, noise_floor_dbm: float,
                  rise_db: float = 3.0) -> float:
    """The largest blocker (dBm) at ``offset`` that raises a channel's noise floor
    (``noise_floor_dbm`` in its ``bandwidth``) by at most ``rise_db`` through reciprocal mixing."""
    allowed = noise_floor_dbm + 10 * math.log10(10 ** (rise_db / 10) - 1)
    return float(allowed - reciprocal_mixing(lo, offset, bandwidth, 0.0))


def snr_jitter(f_in: float, jitter: float) -> float:
    """SNR (dB) of a full-scale sine at ``f_in`` sampled with ``jitter`` s rms (white):
    -20 log10(2 pi f_in jitter)."""
    return float(-20 * math.log10(2 * math.pi * f_in * jitter))


def adc_snr(f_in: float, jitter: float = 0.0, bits: int | None = None,
            noise_lsb: float = 0.0, snr_thermal_db: float | None = None) -> float:
    """SNR (dB) of a full-scale sine at ``f_in``: quantisation of ``bits`` (6.02 N + 1.76),
    aperture or clock ``jitter`` (s rms), input noise ``noise_lsb`` (rms) and a data sheet's
    thermal SNR, as independent noise powers."""
    parts = []
    if jitter > 0:
        parts.append(10 ** (-snr_jitter(f_in, jitter) / 10))
    if bits:
        parts.append(10 ** (-(6.02 * bits + 1.76) / 10))
        if noise_lsb > 0:  # noise power over the full-scale sine's power (2^N LSB peak-to-peak)
            parts.append(noise_lsb**2 / (2.0 ** (2 * bits) / 8))
    if snr_thermal_db is not None:
        parts.append(10 ** (-snr_thermal_db / 10))
    if not parts:
        return math.inf
    return float(-10 * math.log10(sum(parts)))


def sine_snr(samples, fs: float, f_in: float | None = None, exclude_harmonics: int = 0,
             bins: int = 3) -> float:
    """SNR (dB) of sampled data holding one sine: the sine's power (its bin and ``bins``
    either side, Blackman-Harris window) over the rest, DC left out. ``exclude_harmonics``
    leaves out that many harmonics as well (SINAD when 0)."""
    from scipy.signal import windows

    x = np.asarray(samples, dtype=float)
    x = x - x.mean()
    w = windows.blackmanharris(x.size, sym=False)
    p = np.abs(np.fft.rfft(x * w)) ** 2
    p[:bins + 1] = 0.0
    k0 = int(np.argmax(p)) if f_in is None else round(f_in / fs * x.size)
    sig = p[max(0, k0 - bins):k0 + bins + 1].sum()
    mask = np.ones(p.size, bool)
    mask[:bins + 1] = False
    mask[max(0, k0 - bins):k0 + bins + 1] = False
    for h in range(2, 2 + exclude_harmonics):
        kh = _alias(h * k0, x.size)
        mask[max(0, kh - bins):kh + bins + 1] = False
    return float(10 * math.log10(sig / p[mask].sum()))


def _alias(k, n):
    k = k % n
    return n - k if k > n // 2 else k


@dataclass
class ADCJitter:
    """Jitter-limited SNR of a converter at an input frequency, against a minimum."""

    f_in: float
    jitter: float
    bits: int | None = None
    min_snr_db: float | None = None
    noise_lsb: float = 0.0

    @property
    def snr_db(self) -> float:
        return adc_snr(self.f_in, self.jitter, self.bits, self.noise_lsb)

    @property
    def jitter_snr_db(self) -> float:
        return snr_jitter(self.f_in, self.jitter)

    @property
    def passed(self) -> bool:
        return self.min_snr_db is None or self.snr_db >= self.min_snr_db

    def summary(self) -> dict:
        return {"f_in_hz": self.f_in, "jitter_s": self.jitter, "snr_db": self.snr_db,
                "jitter_snr_db": self.jitter_snr_db, "min_snr_db": self.min_snr_db}


# jitter in time -----------------------------------------------------------------------------
def tie(n: int, f_edges: float, f0: float, jitter: float = 0.0, phase_noise=None,
        seed: int = 1) -> np.ndarray:
    """Time interval error (s) of ``n`` edges ``1 / f_edges`` apart on a carrier ``f0``: white
    Gaussian ``jitter`` (s rms) plus phase noise drawn from ``phase_noise`` (a PhaseNoise or
    (offset, dBc/Hz) points) between ``f_edges / (2 n)`` and ``f_edges / 2``: each frequency
    bin carries the profile's exact power over its width. Deterministic for a seed."""
    rng = np.random.default_rng(int(seed))
    out = np.zeros(int(n))
    if phase_noise is not None and n >= 4:
        pn = phase_noise if isinstance(phase_noise, PhaseNoise) else PhaseNoise(phase_noise)
        m = int(n)
        k = np.arange(1, m // 2 + 1)
        df = f_edges / m
        edges = np.concatenate([(k - 0.5) * df, [(k[-1] + 0.5) * df]])
        edges[-1] = min(edges[-1], f_edges / 2)
        var = 2 * pn.band_integrals(edges)  # rad^2 a bin, both sidebands
        # irfft: x = (X_0 + sum_k 2 Re(X_k e^...)) / m
        amp = m * np.sqrt(var / 2)  # E|X_k|^2 = var m^2 / 2
        spec = np.zeros(m // 2 + 1, dtype=complex)
        spec[1:] = amp * (rng.standard_normal(k.size) + 1j * rng.standard_normal(k.size)) / np.sqrt(2)
        if m % 2 == 0:  # the Nyquist bin is real
            spec[-1] = m * np.sqrt(var[-1]) * rng.standard_normal()
        phi = np.fft.irfft(spec, m)
        out += phi / (2 * math.pi * f0)
    if jitter > 0:
        out += float(jitter) * rng.standard_normal(int(n))
    return out


@dataclass
class JitterReport:
    """Jitter measured on a clock (:func:`measure_jitter`)."""

    edges: np.ndarray  # s
    tie: np.ndarray  # s, against the fitted ideal grid
    f0: float  # fitted edge rate (Hz)
    max_rms: float | None = None
    max_pp: float | None = None

    @property
    def rms(self) -> float:
        return float(np.std(self.tie))

    @property
    def pp(self) -> float:
        return float(np.ptp(self.tie)) if self.tie.size else 0.0

    @property
    def period_jitter(self) -> float:
        """RMS deviation of the periods from their mean."""
        return float(np.std(np.diff(self.edges))) if self.edges.size > 2 else 0.0

    @property
    def cycle_to_cycle(self) -> float:
        """RMS difference of successive periods."""
        return float(np.sqrt(np.mean(np.diff(np.diff(self.edges)) ** 2))) if self.edges.size > 3 else 0.0

    def phase_noise(self, nperseg: int | None = None) -> PhaseNoise:
        """L(f) from the TIE (Welch, Hann), from ``f0 / nperseg`` to ``f0 / 2``."""
        from scipy.signal import welch

        nper = int(nperseg or min(self.tie.size, 1024))
        f, s_t = welch(self.tie - self.tie.mean(), fs=self.f0, nperseg=nper)
        s_phi = s_t * (2 * math.pi * self.f0) ** 2
        keep = f > 0
        l_db = 10 * np.log10(np.maximum(s_phi[keep] / 2, 1e-300))
        return PhaseNoise(list(zip(f[keep], l_db, strict=True)), self.f0, "measured")

    @property
    def passed(self) -> bool:
        ok = self.max_rms is None or self.rms <= self.max_rms
        return bool(ok and (self.max_pp is None or self.pp <= self.max_pp))

    def summary(self) -> dict:
        return {"edges": int(self.edges.size), "f0_hz": self.f0, "tie_rms_s": self.rms,
                "tie_pp_s": self.pp, "period_jitter_s": self.period_jitter,
                "cycle_to_cycle_s": self.cycle_to_cycle, "max_rms_s": self.max_rms,
                "max_pp_s": self.max_pp}

    def curves(self) -> dict:
        out = {"Time interval error": {"series": {"TIE": (self.edges, self.tie)},
                                       "x": "time (s)", "y": "s"}}
        if self.tie.size >= 16:
            pn = self.phase_noise()
            out["Phase noise from TIE"] = {"series": {"L(f)": (pn.f, pn.l_db)},
                                           "x": "offset (Hz)", "y": "dBc/Hz", "logx": True}
        return out


def measure_jitter(clock, edge: str = "rise", vth: float | None = None, window=None,
                   max_rms: float | None = None, max_pp: float | None = None) -> JitterReport:
    """Jitter of a clock (a Waveform or a DigitalTrace) from its ``edge`` crossings of ``vth``
    (default: mid-swing): the ideal grid is a least-squares line through the edge times, the TIE
    each edge's distance from it. ``window`` (t0, t1) keeps the edges inside it (skip start-up)."""
    from quirket.si import _edges

    e = np.asarray(_edges(clock, edge, vth), dtype=float)
    if window is not None:
        e = e[(e >= window[0]) & (e <= window[1])]
    if e.size < 3:
        raise ValueError(f"jitter needs at least 3 edges; the clock has {e.size} in the window")
    per0 = float(np.median(np.diff(e)))
    k = np.round((e - e[0]) / per0)
    a = np.column_stack([np.ones_like(k), k])
    (t0, per), *_ = np.linalg.lstsq(a, e, rcond=None)
    tie_ = e - (t0 + per * k)
    return JitterReport(e, tie_, 1.0 / per, max_rms, max_pp)
