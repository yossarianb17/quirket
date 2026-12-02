"""BER versus Eb/N0 through a channel, by Monte Carlo and by a semi-analytic method.

Eb/N0 is referred to the link input (the antenna port): ``N0 = k T0`` with the source at T0.
The receiving chain's noise figure ``nf_db`` adds its input-referred noise there, so the
noise that reaches the decisions is ``N0 (T_source / T0 + F - 1)`` filtered by the channel and
the matched filter, exactly as the signal is.

The receiver is the reference receiver of a test set: matched RRC filter, symbol timing
(fractional, by band-limited interpolation) and complex gain (carrier phase and amplitude) estimated from the known symbols, no
equaliser. What is left is the board: noise figure, and the intersymbol interference of the
path's ripple and group delay.

Semi-analytic: the noise-free decision samples give each bit's margin m; with Gaussian noise of
standard deviation s per real dimension at the decisions, P(bit error) = Q(m / s), averaged over
the bits. It reaches BERs that Monte Carlo cannot count.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.signal import fftconvolve
from scipy.special import erfc

from quirket.comms.channel import Channel
from quirket.comms.modem import Modem
from quirket.comms.modem import bits as make_bits
from quirket.comms.noise import T0


def _frac(z, pos, half: int = 16):
    """``z`` at fractional sample positions ``pos`` (Hann-windowed sinc, ``2 half`` taps)."""
    pos = np.asarray(pos, dtype=float)
    i0 = np.floor(pos).astype(int)
    frac = pos - i0
    k = np.arange(-half + 1, half + 1)
    x = k[None, :] - frac[:, None]
    w = np.sinc(x) * (0.5 + 0.5 * np.cos(np.pi * x / half))
    ii = np.clip(i0[:, None] + k[None, :], 0, z.size - 1)
    return np.sum(z[ii] * w, axis=1)


def sync_symbols(z, sym, use, base: int, sps: int, max_d: int):
    """Data-aided timing and gain on a matched-filter output ``z``: the sample offset (whole
    samples from ``-sps`` to ``max_d``, then fractional by golden section on band-limited
    interpolation) that maximises the correlation with the known symbols ``sym[use]``, and
    the complex gain there. Returns (decision positions, gain, offset in samples)."""
    k = np.arange(sym.size)
    best, best_d = -1.0, 0
    for d in range(-sps, max_d + 1):
        ii = base + d + k[use] * sps
        if ii[0] < 0 or ii[-1] >= z.size:
            continue
        c = abs(np.vdot(sym[use], z[ii]))
        if c > best:
            best, best_d = c, d

    def corr(mu):
        return abs(np.vdot(sym[use], _frac(z, base + best_d + mu + k[use] * sps)))

    a_, b_ = -0.75, 0.75
    g = (np.sqrt(5.0) - 1.0) / 2.0
    c1, c2 = b_ - g * (b_ - a_), a_ + g * (b_ - a_)
    f1, f2 = corr(c1), corr(c2)
    for _ in range(30):
        if f1 > f2:
            b_, c2, f2 = c2, c1, f1
            c1 = b_ - g * (b_ - a_)
            f1 = corr(c1)
        else:
            a_, c1, f1 = c1, c2, f2
            c2 = a_ + g * (b_ - a_)
            f2 = corr(c2)
    mu = (a_ + b_) / 2.0
    idx = base + best_d + mu + k * sps
    zk = _frac(z, idx)
    gain = np.vdot(sym[use], zk[use]) / np.vdot(sym[use], sym[use])
    return idx, complex(gain), best_d + mu


def q_func(x):
    return 0.5 * erfc(np.asarray(x, dtype=float) / np.sqrt(2.0))


def ber_theory(ebn0_db, kind: str = "qpsk"):
    """Bit error rate of coherent BPSK or Gray QPSK on AWGN: Q(sqrt(2 Eb/N0))."""
    if kind.lower() not in ("bpsk", "qpsk"):
        raise ValueError(kind)
    return q_func(np.sqrt(2.0 * 10.0 ** (np.asarray(ebn0_db, dtype=float) / 10.0)))


@dataclass
class LinkResult:
    ebn0_db: np.ndarray
    ber: np.ndarray
    method: str
    ideal: np.ndarray
    errors: np.ndarray | None = None
    bits: np.ndarray | None = None
    evm_db: float = float("nan")
    gain: complex = 0j
    delay: float = 0.0
    noise_gain: float = 1.0
    extra: dict = field(default_factory=dict)

    def at_ber(self, target: float) -> float:
        """Eb/N0 (dB) where the curve crosses ``target`` (log-linear interpolation)."""
        lb = np.log10(np.maximum(self.ber, 1e-300))
        if not (lb.min() <= np.log10(target) <= lb.max()):
            return float("nan")
        k = np.argsort(lb)
        return float(np.interp(np.log10(target), lb[k], self.ebn0_db[k]))


class Link:
    """A modem through a channel with a receiving noise figure.

    ``rs`` symbols per second; the sample rate is ``rs * modem.sps``. ``channel`` is a
    :class:`~quirket.comms.channel.Channel` (or anything with ``apply(x, fs)`` and ``pad``);
    None is an ideal channel. ``t0``: time of the first sample (for time-varying channels).
    """

    def __init__(self, modem: Modem, rs: float, channel=None, nf_db: float = 0.0,
                 t_source: float = T0, n_sym: int = 4096, pattern="random", seed: int = 1,
                 t0: float = 0.0, guard: int | None = None):
        self.modem, self.rs = modem, float(rs)
        self.fs = self.rs * modem.sps
        self.channel = channel if channel is not None else Channel.ideal()
        self.nf_db, self.t_source = float(nf_db), float(t_source)
        self.t0 = float(t0)
        self.bits = make_bits(n_sym * modem.bps, pattern, seed)
        self.sym = modem.map(self.bits)
        self.guard = modem.span if guard is None else int(guard)
        self._clean = None

    # noise-free path ----------------------------------------------------------------------
    @property
    def noise_factor(self) -> float:
        """Input noise relative to k T0: T_source / T0 + F - 1."""
        return self.t_source / T0 + 10.0 ** (self.nf_db / 10.0) - 1.0

    def symbol_times(self) -> np.ndarray:
        """Time each symbol peaks at the transmitter (input of the channel)."""
        m = self.modem
        return self.t0 + (np.arange(self.sym.size) * m.sps + (m.h.size - 1) / 2) / self.fs

    def _filter(self, x):
        y = self.channel.apply(x, self.fs, self.channel.pad(self.fs))
        return fftconvolve(y, self.modem.h[::-1].conj())

    def clean(self, sync=None):
        """Noise-free decisions: dict with z (normalised decision samples), gain, delay
        (s), idx (fractional sample position of each decision), noise_gain (sum |g|^2 / |gain|^2 of the
        channel and matched filter), evm_db. ``sync``: boolean mask or slice of the symbols
        used to estimate timing and gain (default: all inside the guard)."""
        if self._clean is not None and sync is None:
            return self._clean
        m = self.modem
        x = m.modulate(self.sym)
        z = self._filter(x)
        base = m.h.size - 1
        use = np.zeros(self.sym.size, dtype=bool)
        if sync is None:
            use[self.guard:self.sym.size - self.guard] = True
        else:
            use[sync] = True
        max_d = min(z.size - base - (self.sym.size - 1) * m.sps - 1,
                    int(np.ceil(abs(self.channel.delay) * self.fs)) + 4 * m.sps)
        idx, gain, d = sync_symbols(z, self.sym, use, base, m.sps, max_d)
        zk = _frac(z, idx)
        zn = zk / gain
        # noise path: white noise through the channel and the matched filter, in the frequency
        # domain (a fractional delay has long sinc tails that a short impulse would cut off)
        n = 1 << 16
        fb = np.fft.fftfreq(n, 1.0 / self.fs)
        hm = np.fft.fft(m.h[::-1].conj(), n)
        noise_gain = float(np.mean(np.abs(self.channel.response(fb) * hm) ** 2)
                           / abs(gain) ** 2)
        err = zn[use] - self.sym[use]
        evm = np.sqrt(np.mean(np.abs(err) ** 2) / np.mean(np.abs(self.sym[use]) ** 2))
        out = {"z": zn, "gain": complex(gain), "delay": d / self.fs, "idx": idx, "raw": z,
               "noise_gain": noise_gain, "evm_db": float(20 * np.log10(max(evm, 1e-30))),
               "use": use}
        if sync is None:
            self._clean = out
        return out

    def _sigma2(self, ebn0_db):
        """Complex noise variance per input sample for unit-energy symbols."""
        ebn0 = 10.0 ** (np.asarray(ebn0_db, dtype=float) / 10.0)
        return self.noise_factor / (self.modem.bps * ebn0)

    def _counted(self):
        sel = np.zeros(self.sym.size, dtype=bool)
        sel[self.guard:self.sym.size - self.guard] = True
        return sel

    # BER --------------------------------------------------------------------------------
    def semi_analytic(self, ebn0_db, sync=None, per_symbol: bool = False) -> LinkResult:
        ebn0_db = np.atleast_1d(np.asarray(ebn0_db, dtype=float))
        c = self.clean(sync)
        sel = self._counted()
        marg = self.modem.margins(c["z"], self.sym).reshape(self.sym.size, -1)
        sig_r = np.sqrt(self._sigma2(ebn0_db) * c["noise_gain"] / 2.0)  # per real dimension
        p = q_func(marg[sel][None, :, :] / sig_r[:, None, None])
        ber = p.mean(axis=(1, 2))
        res = LinkResult(ebn0_db, ber, "semi-analytic", ber_theory(ebn0_db, self.modem.kind),
                         evm_db=c["evm_db"], gain=c["gain"], delay=c["delay"],
                         noise_gain=c["noise_gain"])
        if per_symbol:
            res.extra["p_symbol"] = q_func(marg[None, :, :] / sig_r[:, None, None]).mean(axis=2)
        return res

    def monte_carlo(self, ebn0_db, min_errors: int = 200, max_bits: float = 2e7,
                    seed: int = 7, sync=None) -> LinkResult:
        """Count errors with Gaussian noise until every point has ``min_errors`` or
        ``max_bits`` bits have been sent. Noise is added at the input and filtered with the
        signal; the receiver keeps the timing and gain found on the noise-free signal."""
        ebn0_db = np.atleast_1d(np.asarray(ebn0_db, dtype=float))
        c = self.clean(sync)
        m = self.modem
        sel = self._counted()
        rng = np.random.default_rng(seed)
        n_in = m.modulate(self.sym).size
        s2 = self._sigma2(ebn0_db)
        errors = np.zeros(ebn0_db.size, dtype=np.int64)
        nbits = np.zeros(ebn0_db.size, dtype=np.int64)
        ref = self.bits.reshape(self.sym.size, -1)[sel].ravel()
        per_block = ref.size
        while True:
            todo = (errors < min_errors) & (nbits < max_bits)
            if not todo.any():
                break
            u = (rng.standard_normal(n_in) + 1j * rng.standard_normal(n_in)) / np.sqrt(2.0)
            zu = _frac(self._filter(u), c["idx"]) / c["gain"]
            for p in np.flatnonzero(todo):
                zd = c["z"] + np.sqrt(s2[p]) * zu
                got = m.demap(zd).reshape(self.sym.size, -1)[sel].ravel()
                errors[p] += int(np.count_nonzero(got != ref))
                nbits[p] += per_block
        ber = errors / np.maximum(nbits, 1)
        return LinkResult(ebn0_db, ber, "Monte Carlo", ber_theory(ebn0_db, m.kind),
                          errors=errors, bits=nbits, evm_db=c["evm_db"], gain=c["gain"],
                          delay=c["delay"], noise_gain=c["noise_gain"])
