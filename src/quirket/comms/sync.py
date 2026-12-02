"""Phase noise and tracking receivers (M6 stage E2).

Decision: vault/Milestones/M6-rf/Decisions/RF - sync.md.

:class:`PhaseNoise` turns an oscillator's single-sideband phase noise mask L(f) (dBc/Hz at
offsets, straight lines on a log-frequency axis between the points) into a sampled phase phi(t)
whose two-sided spectrum is L(|f|) rad^2/Hz (the small-angle relation), by shaping white
Gaussian noise in the frequency domain.

The tracking receiver (:class:`LoopReceiver`) replaces the reference receiver of
:class:`~quirket.comms.ber.Link` (timing and gain found once from the known symbols) by the two
loops of a real demodulator, run symbol by symbol on the matched filter output:

- timing: a Gardner detector (two samples per symbol, phase independent) with a proportional
  plus integral loop filter, interpolating the matched filter output at fractional positions;
- carrier: a decision-directed detector Im(y conj(d)) with a proportional plus integral loop
  filter (second order: tracks a phase step to zero and a frequency offset to zero phase
  error).

Loop gains follow from the noise bandwidth B_L and damping zeta (Rice, "Digital
Communications: A Discrete-Time Approach", 2009, eq. C.56 to C.61). Each detector's gain is
measured on the noise-free signal, so the loop bandwidth is what was asked for whatever the
channel does to the pulse. Acquisition is by a known preamble (the receiver starts locked at
the reference timing and phase); the loops then track phase noise, a carrier offset and a
sample clock offset. :func:`loop_error_transfer` gives the linear error transfer used to
predict the residual phase error.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np

from quirket.comms.ber import Link, LinkResult, _frac, ber_theory, q_func


# phase noise ---------------------------------------------------------------------------------
class PhaseNoise:
    """Oscillator phase noise from a mask ``[(offset_hz, dBc_per_hz), ...]`` (increasing
    offsets). Below the first offset the level is held; above the last it is held (a floor)."""

    def __init__(self, mask, name: str = ""):
        m = sorted((float(f), float(l)) for f, l in mask)
        if len(m) < 1 or m[0][0] <= 0:
            raise ValueError("phase noise mask: positive offsets, at least one point")
        self.f = np.array([p[0] for p in m])
        self.l_db = np.array([p[1] for p in m])
        self.name = name

    def l_dbc(self, f) -> np.ndarray:
        """L(f) in dBc/Hz at offsets ``f`` (Hz, |f| used)."""
        lf = np.log10(np.maximum(np.abs(np.asarray(f, dtype=float)), 1e-300))
        return np.interp(lf, np.log10(self.f), self.l_db)

    def psd(self, f) -> np.ndarray:
        """Two-sided phase spectrum S_phi(f) = L(|f|) in rad^2/Hz."""
        return 10.0 ** (self.l_dbc(f) / 10.0)

    def variance(self, f_lo: float, f_hi: float) -> float:
        """Phase variance (rad^2) from offsets f_lo to f_hi, both sidebands: 2 int L(f) df,
        exact for the piecewise power law of the mask."""
        inner = self.f[(self.f > f_lo) & (self.f < f_hi)]
        edges = np.unique(np.concatenate([[f_lo, f_hi], inner]))
        total = 0.0
        for a, b in pairwise(edges):
            la, lb = self.psd(a), self.psd(b)
            k = np.log(lb / la) / np.log(b / a)  # L ~ f^k on this piece
            if abs(k + 1.0) < 1e-12:
                total += la * a * np.log(b / a)
            else:
                total += la * a / (k + 1.0) * ((b / a) ** (k + 1.0) - 1.0)
        return float(2.0 * total)

    def rms_deg(self, f_lo: float, f_hi: float) -> float:
        return float(np.degrees(np.sqrt(self.variance(f_lo, f_hi))))

    def sample(self, n: int, fs: float, rng=None) -> np.ndarray:
        """``n`` samples of phi(t) (rad) at rate ``fs``: white noise shaped by sqrt(S_phi) on
        an FFT grid of at least 4 n points (cut to n, so the lowest offsets are not forced to
        be periodic over the record). Content below fs / grid is not represented."""
        rng = np.random.default_rng(rng)
        m = 1 << int(np.ceil(np.log2(4 * max(n, 2))))
        f = np.fft.fftfreq(m, 1.0 / fs)
        amp = np.sqrt(self.psd(np.where(f == 0, fs / m, f)) * fs * m)
        amp[0] = 0.0
        w = (rng.standard_normal(m) + 1j * rng.standard_normal(m)) / np.sqrt(2.0)
        phi = np.fft.ifft(w * amp).real * np.sqrt(2.0)
        return phi[:n]

    def __repr__(self):
        pts = ", ".join(f"{f:g} Hz {l:g}" for f, l in zip(self.f, self.l_db, strict=True))
        return f"PhaseNoise({self.name!r}: {pts} dBc/Hz)"


# loops ---------------------------------------------------------------------------------------
def pi_gains(bn_t: float, zeta: float = 1.0 / np.sqrt(2.0)) -> tuple[float, float]:
    """Proportional and integral gains (for a unit detector gain) of a second-order loop with
    noise bandwidth ``bn_t`` (times the update interval) and damping ``zeta``."""
    th = bn_t / (zeta + 1.0 / (4.0 * zeta))
    d = 1.0 + 2.0 * zeta * th + th * th
    return 4.0 * zeta * th / d, 4.0 * th * th / d


def loop_error_transfer(f, rate: float, bn_t: float, zeta: float = 1.0 / np.sqrt(2.0)):
    """E(f) = error / input phase of the loop below, at frequencies ``f`` (Hz) for updates at
    ``rate``. The update is theta_{k+1} = theta_k + kp e_k + s_k, s_k = s_{k-1} + ki e_k, with
    e_k = phi_k - theta_k."""
    kp, ki = pi_gains(bn_t, zeta)
    z = np.exp(2j * np.pi * np.asarray(f, dtype=float) / rate)
    zi = 1.0 / z
    filt = kp + ki / (1.0 - zi)
    g = filt * zi / (1.0 - zi)
    return 1.0 / (1.0 + g)


@dataclass
class Loop:
    """Second-order loop settings: noise bandwidth ``bn`` (Hz) and damping ``zeta``."""

    bn: float
    zeta: float = 1.0 / np.sqrt(2.0)


@dataclass
class LoopRun:
    """One noisy block through the tracking receiver."""

    z: np.ndarray  # decisions input (normalised, after both loops)
    theta: np.ndarray  # carrier phase estimate per symbol (rad)
    tau: np.ndarray  # timing estimate per symbol (samples, relative to the reference)
    errors: int = 0
    bits: int = 0
    extra: dict = field(default_factory=dict)


class LoopReceiver:
    """A :class:`~quirket.comms.ber.Link` received by tracking loops, with LO phase noise, a
    carrier frequency offset ``cfo_hz`` and a receive sample clock offset ``sco_ppm``.

    ``carrier`` / ``timing``: :class:`Loop` settings, or None to hold the reference value
    (the reference receiver of the Link). ``settle``: symbols after the guard that are not
    counted (loop pull-in).
    """

    def __init__(self, link: Link, carrier: Loop | None = None, timing: Loop | None = None,
                 phase_noise: PhaseNoise | None = None, cfo_hz: float = 0.0,
                 sco_ppm: float = 0.0, settle: int = 0):
        self.link = link
        self.carrier, self.timing = carrier, timing
        self.phase_noise = phase_noise
        self.cfo_hz, self.sco_ppm = float(cfo_hz), float(sco_ppm)
        self.settle = int(settle)
        c = link.clean()
        self.ref = c
        m = link.modem
        if timing is not None and m.sps % 2:
            raise ValueError("Gardner timing needs an even number of samples per symbol")
        self._kd_t = self._timing_gain() if timing is not None else 1.0

    # signal path -------------------------------------------------------------------------
    def _rx(self, x, rng, s2):
        """Matched filter output of the received waveform: noise (complex variance ``s2`` per
        input sample) added at the input, channel, LO (phase noise, offset), sample clock."""
        link = self.link
        n_in = x.size
        if s2 > 0:
            x = x + np.sqrt(s2 / 2.0) * (rng.standard_normal(n_in) + 1j * rng.standard_normal(n_in))
        y = link.channel.apply(x, link.fs, link.channel.pad(link.fs))
        t = np.arange(y.size) / link.fs
        ph = 2 * np.pi * self.cfo_hz * t
        if self.phase_noise is not None:
            ph = ph + self.phase_noise.sample(y.size, link.fs, rng)
        y = y * np.exp(1j * ph)
        if self.sco_ppm:
            pos = np.arange(y.size) * (1.0 + 1e-6 * self.sco_ppm)
            pos = pos[pos <= y.size - 1]
            y = _frac(y, pos)
        return _mf(y, link.modem.h)

    def _timing_gain(self) -> float:
        """Slope of the mean Gardner output with the timing estimate (per sample, noise-free); the
        loop uses -e / slope, which is (true - estimate) like the carrier detector."""
        z = self.ref["raw"]
        idx = self.ref["idx"]
        use = self.ref["use"]
        h = self.link.modem.sps / 2.0
        d = 0.05

        def mean_e(off):
            y = _frac(z, idx + off)
            mid = _frac(z, idx + off - h)
            e = np.real(np.conj(mid[1:]) * (y[:-1] - y[1:]))
            return float(np.mean(e[use[1:]]))

        return (mean_e(d) - mean_e(-d)) / (2 * d) / abs(self.ref["gain"]) ** 2

    # loops --------------------------------------------------------------------------------
    def track(self, z) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Run the loops over a matched filter output ``z``: (normalised symbol samples,
        carrier phase per symbol, timing offset per symbol in samples)."""
        link, m = self.link, self.link.modem
        idx0 = self.ref["idx"]
        g0 = self.ref["gain"]
        amp = abs(g0)
        n = idx0.size
        rs = link.rs
        h = m.sps / 2.0
        kp_c, ki_c = pi_gains(self.carrier.bn / rs, self.carrier.zeta) if self.carrier \
            else (0.0, 0.0)
        kp_t, ki_t = pi_gains(self.timing.bn / rs, self.timing.zeta) if self.timing \
            else (0.0, 0.0)
        theta, s_c = float(np.angle(g0)), 0.0
        tau, s_t = 0.0, 0.0
        out = np.empty(n, dtype=complex)
        th_k = np.empty(n)
        tau_k = np.empty(n)
        y_prev = 0j
        k_taps = np.arange(-15, 17)
        zs = z.size
        sps = m.sps
        for k in range(n):
            p = idx0[0] + k * sps + tau if self.timing else idx0[k]
            y = _interp(z, p, k_taps, zs)
            if self.timing and k > 0:
                mid = _interp(z, p - h, k_taps, zs)
                e_t = float(np.real(np.conj(mid) * (y_prev - y))) / (-self._kd_t * amp * amp)
                s_t += ki_t * e_t
                tau += kp_t * e_t + s_t
            y_prev = y
            yn = y * np.exp(-1j * theta) / amp
            out[k] = yn
            th_k[k] = theta
            tau_k[k] = (p - idx0[k])
            if self.carrier:
                d = _decide(m.kind, yn)
                e_c = float(np.imag(yn * np.conj(d)) / (abs(d) ** 2))
                s_c += ki_c * e_c
                theta += kp_c * e_c + s_c
        return out, th_k, tau_k

    def run(self, ebn0_db: float | None, rng=None) -> LoopRun:
        """One block: noise at ``ebn0_db`` (None: noise-free), through the loops, errors
        counted outside the guard and the settle period."""
        rng = np.random.default_rng(rng)
        link, m = self.link, self.link.modem
        s2 = 0.0 if ebn0_db is None else float(link._sigma2(ebn0_db))
        x = m.modulate(link.sym)
        z = self._rx(x, rng, s2)
        zn, th, tau = self.track(z)
        sel = self.counted()
        ref = link.bits.reshape(link.sym.size, -1)[sel].ravel()
        got = m.demap(zn).reshape(link.sym.size, -1)[sel].ravel()
        # a cycle slip (the carrier loop settling a quarter or half turn away) leaves a run of
        # wrong symbols; flag a block where 64 symbols in a row have 40 % or more wrong
        bad = (got != ref).reshape(int(np.count_nonzero(sel)), -1).any(axis=1)
        win = np.convolve(bad.astype(float), np.ones(64), "valid") / 64 if bad.size >= 64 \
            else np.zeros(1)
        return LoopRun(zn, th, tau, int(np.count_nonzero(got != ref)), int(ref.size),
                       extra={"slip": bool(np.max(win) >= 0.4)})

    def counted(self) -> np.ndarray:
        sel = self.link._counted().copy()
        first = int(np.argmax(sel))
        sel[first:first + self.settle] = False
        return sel

    def monte_carlo(self, ebn0_db, min_errors: int = 200, max_bits: float = 2e6,
                    seed: int = 7) -> LinkResult:
        """Count errors with fresh noise, phase noise and loops per block."""
        ebn0_db = np.atleast_1d(np.asarray(ebn0_db, dtype=float))
        rng = np.random.default_rng(seed)
        errors = np.zeros(ebn0_db.size, dtype=np.int64)
        nbits = np.zeros(ebn0_db.size, dtype=np.int64)
        slips = np.zeros(ebn0_db.size, dtype=np.int64)
        blocks = np.zeros(ebn0_db.size, dtype=np.int64)
        for p, e in enumerate(ebn0_db):
            while errors[p] < min_errors and nbits[p] < max_bits:
                r = self.run(float(e), rng)
                errors[p] += r.errors
                nbits[p] += r.bits
                slips[p] += r.extra["slip"]
                blocks[p] += 1
        ber = errors / np.maximum(nbits, 1)
        res = LinkResult(ebn0_db, ber, "Monte Carlo, tracking loops",
                         ber_theory(ebn0_db, self.link.modem.kind), errors=errors, bits=nbits)
        # slipped blocks are counted as received (no differential coding or pilots to undo
        # them); their number is reported
        res.extra.update(slips=slips, blocks=blocks)
        return res

    def residual_phase_var(self, f_max: float | None = None) -> float:
        """Linear prediction of the carrier loop's phase error variance (rad^2) from the
        phase noise alone: sum over aliases of S_phi(f) |E(f)|^2 for symbol-rate updates."""
        if self.phase_noise is None:
            return 0.0
        rs = self.link.rs
        return phase_error_var(self.phase_noise, rs,
                               self.carrier.bn / rs if self.carrier else 0.0,
                               self.carrier.zeta if self.carrier else 1.0,
                               f_max if f_max is not None else self.link.fs / 2.0,
                               f_min=self.link.fs / (4 * self._n_in()))

    def _n_in(self) -> int:
        return self.link.modem.modulate(self.link.sym).size


def phase_error_var(pn: PhaseNoise, rs: float, bn_t: float, zeta: float, f_max: float,
                    f_min: float, n: int = 20001) -> float:
    """Variance of phi - theta for a loop updated at ``rs`` (bn_t = 0: no loop, the raw phase
    variance between f_min and f_max), integrating S_phi(f) |E(f)|^2 on a log grid."""
    f = np.geomspace(f_min, f_max, n)
    s = pn.psd(f)
    e2 = np.abs(loop_error_transfer(f, rs, bn_t, zeta)) ** 2 if bn_t > 0 else np.ones_like(f)
    return float(2.0 * np.trapezoid(s * e2, f))


def ber_gaussian_phase(ebn0_db, sigma_rad: float, kind: str = "qpsk", n: int = 2001):
    """BER of coherent BPSK or Gray QPSK on AWGN with a Gaussian phase error of standard
    deviation ``sigma_rad`` (slow against the symbol rate), averaged over the phase error."""
    ebn0 = 10.0 ** (np.atleast_1d(np.asarray(ebn0_db, dtype=float)) / 10.0)
    if sigma_rad <= 0:
        return ber_theory(ebn0_db, kind)
    th = np.linspace(-6 * sigma_rad, 6 * sigma_rad, n)
    w = np.exp(-0.5 * (th / sigma_rad) ** 2)
    w /= np.trapezoid(w, th)
    a = np.sqrt(2.0 * ebn0)[:, None]
    if kind == "bpsk":
        p = q_func(a * np.cos(th)[None, :])
    elif kind == "qpsk":
        p = 0.5 * (q_func(a * (np.cos(th) - np.sin(th))[None, :])
                   + q_func(a * (np.cos(th) + np.sin(th))[None, :]))
    else:
        raise ValueError(kind)
    return np.trapezoid(p * w[None, :], th, axis=1)


# helpers ------------------------------------------------------------------------------------
def _mf(y, h):
    from scipy.signal import fftconvolve

    return fftconvolve(y, h[::-1].conj())


def _interp(z, pos, k, size, half: int = 16):
    i0 = int(np.floor(pos))
    x = k - (pos - i0)
    w = np.sinc(x) * (0.5 + 0.5 * np.cos(np.pi * x / half))
    ii = np.clip(i0 + k, 0, size - 1)
    return complex(np.dot(z[ii], w))


def _decide(kind: str, y: complex) -> complex:
    if kind == "bpsk":
        return complex(1.0 if y.real >= 0 else -1.0)
    return complex((1.0 if y.real >= 0 else -1.0), (1.0 if y.imag >= 0 else -1.0)) / np.sqrt(2.0)
