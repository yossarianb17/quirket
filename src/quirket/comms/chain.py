"""A receive chain at absolute power levels, with nonlinear stages and interferers (M6 stage C1).

:class:`ChainLink` sends a modem's waveform at an absolute input power (dBm at the chain input,
the antenna port) through a list of stages, each one of

- a linear channel (:class:`~quirket.comms.channel.Channel`, a switched channel, anything with
  ``apply(x, fs, pad)``, ``pad(fs)``, ``response(f_bb)`` and ``delay``),
- a memoryless nonlinearity (:class:`~quirket.rf.nonlinear.Nonlinear`: compression, a limiter,
  a passband polynomial),
- a :class:`NoiseSource`: the input-referred noise k T0 (F - 1) of the stage that follows it, so
  an amplifier is ``[NoiseSource(nf), Compression(...)]`` and a passive filter is
  ``[NoiseSource(-gain_db), Channel(...)]``.

:class:`Interferer` signals (tones or modulated carriers) enter at the chain input at offsets
from the wanted carrier, in the same envelope, so whatever the linear stages pass of them and
whatever the nonlinear stages do with them (gain compression of the wanted signal,
intermodulation and cross-modulation onto it) reaches the decisions. The sample rate is chosen
wide enough that third-order products of the farthest interferer do not alias into the
band.

The receiver is the one of :class:`~quirket.comms.ber.Link`: matched filter, data-aided
fractional timing and complex gain found on the noise-free output (interferers included).

Semi-analytic BER: the noise-free decisions (with the interferers' deterministic leftovers)
give each bit's margin, and Gaussian noise of one variance at the decisions gives the error
probability. That variance is either propagated (the noise power through the linear stages'
responses and, at each nonlinear stage, its small-signal power gain on top of the waveform
there, :meth:`~quirket.rf.nonlinear.Nonlinear.noise_power_gain`) or measured from a few noisy
runs. Propagation adds noise powers, which is wrong once two stages compress on the same strong
signal: each turns noise at f into noise at the image 2 f_b - f of the blocker f_b, and the
second stage brings the image back coherently. :meth:`ChainLink.monte_carlo` runs the noisy
waveform through every stage and is the reference.

Eb/N0 is reported as P_in / (k T0 R_b): the level a noiseless receiver would need, so the
distance to the theory curve is the chain's whole penalty (noise figure, ISI, interference).

Decision: vault/Milestones/M6-rf/Decisions/RF - nonlinear.md.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import fftconvolve

from quirket.comms.ber import LinkResult, _frac, ber_theory, q_func, sync_symbols
from quirket.comms.modem import Modem
from quirket.comms.modem import bits as make_bits
from quirket.comms.noise import K_B, T0
from quirket.rf.nonlinear import Nonlinear, dbm_to_w


@dataclass
class NoiseSource:
    """Input-referred noise of the following stage: k T0 (F - 1) per Hz added at this point."""

    nf_db: float
    name: str = ""

    @property
    def density(self) -> float:
        return K_B * T0 * (10.0 ** (self.nf_db / 10.0) - 1.0)


@dataclass
class Interferer:
    """A signal at ``offset`` Hz from the wanted carrier, ``p_dbm`` at the chain input.
    ``rs`` None is a CW tone; otherwise a QPSK carrier at ``rs`` symbols/s with RRC
    ``alpha``, its own random symbols from ``seed``. ``phase`` (rad) of a tone."""

    offset: float
    p_dbm: float
    rs: float | None = None
    alpha: float = 0.35
    seed: int = 11
    phase: float = 0.3
    name: str = ""

    @property
    def half_width(self) -> float:
        return 0.0 if self.rs is None else self.rs * (1.0 + self.alpha) / 2.0

    def waveform(self, n: int, fs: float) -> np.ndarray:
        """``n`` samples at ``fs``, in sqrt(W), mean power ``p_dbm``."""
        t = np.arange(n) / fs
        if self.rs is None:
            base = np.ones(n, dtype=complex) * np.exp(1j * self.phase)
        else:
            # QPSK impulses through an exact (circular, frequency-domain) RRC: no sidelobes
            # from a truncated filter, so the carrier stays inside rs (1 + alpha) / 2
            sps = fs / self.rs
            n_sym = int(n // sps)
            rng = np.random.default_rng(self.seed)
            sym = ((2 * rng.integers(0, 2, n_sym) - 1) + 1j * (2 * rng.integers(0, 2, n_sym) - 1))
            pos = np.round(np.arange(n_sym) * sps).astype(int)
            up = np.zeros(n, dtype=complex)
            up[pos[pos < n]] = sym[pos < n]
            f = np.abs(np.fft.fftfreq(n, 1.0 / fs)) / self.rs
            lo, hi = (1 - self.alpha) / 2, (1 + self.alpha) / 2
            h = np.where(f <= lo, 1.0, 0.0)
            band = (f > lo) & (f < hi)
            if self.alpha > 0:
                h[band] = np.cos(np.pi / (2 * self.alpha) * (f[band] - lo))
            base = np.fft.ifft(np.fft.fft(up) * h)
            base = base / np.sqrt(np.mean(np.abs(base) ** 2))
        return np.sqrt(dbm_to_w(self.p_dbm)) * base * np.exp(2j * np.pi * self.offset * t)


def _is_linear(stage) -> bool:
    return hasattr(stage, "response") and hasattr(stage, "apply")


class ChainLink:
    """A modem at ``rs`` symbols/s through ``stages`` with ``interferers``.

    ``sps`` (samples per symbol) defaults to the smallest that is at least ``modem.sps`` and
    gives ``fs >= 2 (3 f_max + B / 2)``, f_max the farthest interferer edge and B the wanted
    signal width; ``t_source`` is the source (antenna) noise temperature.
    """

    def __init__(self, modem: Modem, rs: float, stages, interferers=(), t_source: float = T0,
                 n_sym: int = 2048, pattern="random", seed: int = 1, sps: int | None = None,
                 guard: int | None = None):
        self.rs = float(rs)
        self.stages = list(stages)
        for s in self.stages:
            if not (isinstance(s, (Nonlinear, NoiseSource)) or _is_linear(s)):
                raise TypeError(f"stage {s!r}: a channel, a Nonlinear or a NoiseSource")
        self.interferers = list(interferers)
        f_max = max((abs(i.offset) + i.half_width for i in self.interferers), default=0.0)
        bw = self.rs * (1.0 + modem.alpha)
        need = int(np.ceil(2.0 * (3.0 * f_max + bw / 2.0) / self.rs))
        sps = max(modem.sps, need) if sps is None else int(sps)
        self.modem = Modem(modem.kind, sps=sps, alpha=modem.alpha, span=modem.span)
        self.fs = self.rs * sps
        self.t_source = float(t_source)
        self.bits = make_bits(n_sym * self.modem.bps, pattern, seed)
        self.sym = self.modem.map(self.bits)
        self.guard = self.modem.span if guard is None else int(guard)
        self._x = self.modem.modulate(self.sym)  # unit-energy symbols: mean power 1 / sps
        self._intf = sum((i.waveform(self._x.size, self.fs) for i in self.interferers),
                         np.zeros(self._x.size, dtype=complex))
        self._clean = {}

    # levels -----------------------------------------------------------------------------
    @property
    def rb(self) -> float:
        return self.rs * self.modem.bps

    def ebn0_db(self, p_in_dbm):
        """P_in / (k T0 R_b) in dB."""
        return np.asarray(p_in_dbm, dtype=float) - 10.0 * np.log10(K_B * T0 * self.rb / 1e-3)

    def p_in_dbm(self, ebn0_db):
        return np.asarray(ebn0_db, dtype=float) + 10.0 * np.log10(K_B * T0 * self.rb / 1e-3)

    def _input(self, p_in_dbm: float) -> np.ndarray:
        return np.sqrt(dbm_to_w(p_in_dbm) * self.modem.sps) * self._x + self._intf

    # running the chain -------------------------------------------------------------------
    def run(self, p_in_dbm: float, rng=None, trace: bool = False):
        """The chain output for wanted power ``p_in_dbm`` (dBm). With ``rng``, thermal noise
        from the source and every NoiseSource is added; ``trace`` also returns the waveform
        at the input of every stage."""
        x = self._input(p_in_dbm)
        if rng is not None:
            x = x + self._noise(rng, x.size, K_B * self.t_source)
        seen = []
        for s in self.stages:
            seen.append(x)
            if isinstance(s, NoiseSource):
                if rng is not None:
                    x = x + self._noise(rng, x.size, s.density)
            elif isinstance(s, Nonlinear):
                x = s.apply(x)
            else:
                x = s.apply(x, self.fs, s.pad(self.fs))
        return (x, seen) if trace else x

    def _noise(self, rng, n, density):
        sd = np.sqrt(density * self.fs / 2.0)
        return sd * (rng.standard_normal(n) + 1j * rng.standard_normal(n))

    def _mf(self, y):
        return fftconvolve(y, self.modem.h[::-1].conj())

    @property
    def delay(self) -> float:
        return float(sum(getattr(s, "delay", 0.0) for s in self.stages if _is_linear(s)))

    def clean(self, p_in_dbm: float) -> dict:
        """Noise-free decisions at ``p_in_dbm``: z (normalised), gain (sqrt W of decision per
        unit symbol), idx, noise_var (complex noise variance at the decisions, normalised),
        evm_db (interferers and distortion included), small_signal_gain_db (wanted path)."""
        key = round(float(p_in_dbm), 9)
        if key in self._clean:
            return self._clean[key]
        m = self.modem
        y, seen = self.run(p_in_dbm, trace=True)
        z = self._mf(y)
        base = m.h.size - 1
        use = np.zeros(self.sym.size, dtype=bool)
        use[self.guard:self.sym.size - self.guard] = True
        max_d = min(z.size - base - (self.sym.size - 1) * m.sps - 1,
                    int(np.ceil(abs(self.delay) * self.fs)) + 4 * m.sps)
        idx, gain, _ = sync_symbols(z, self.sym, use, base, m.sps, max_d)
        zn = _frac(z, idx) / gain
        # noise: PSD (W/Hz) on a frequency grid, propagated stage by stage
        n = 1 << 16
        fb = np.fft.fftfreq(n, 1.0 / self.fs)
        psd = np.full(n, K_B * self.t_source)
        g_ss = np.ones(n)
        for s, x_in in zip(self.stages, seen, strict=True):
            if isinstance(s, NoiseSource):
                psd = psd + s.density
            elif isinstance(s, Nonlinear):
                lo, hi = self._span(x_in)
                psd = psd * s.noise_power_gain(np.abs(x_in[lo:hi]))
                g_ss = g_ss * abs(s.g0) ** 2
            else:
                r2 = np.abs(s.response(fb)) ** 2
                psd = psd * r2
                g_ss = g_ss * r2
        hm2 = np.abs(np.fft.fft(m.h[::-1].conj(), n)) ** 2
        noise_var = float(np.mean(psd * self.fs * hm2) / abs(gain) ** 2)
        err = zn[use] - self.sym[use]
        evm = np.sqrt(np.mean(np.abs(err) ** 2) / np.mean(np.abs(self.sym[use]) ** 2))
        g_lin = abs(gain) ** 2 / (dbm_to_w(p_in_dbm) * m.sps)
        out = {"z": zn, "gain": complex(gain), "idx": idx, "use": use, "noise_var": noise_var,
               "evm_db": float(20 * np.log10(max(evm, 1e-30))),
               "gain_db": float(10 * np.log10(g_lin)),
               "small_signal_gain_db": float(10 * np.log10(g_ss[0]))}
        self._clean[key] = out
        return out

    def _span(self, x):
        """Samples of the counted symbols (outside the guard) in a stage's input."""
        m = self.modem
        lo = self.guard * m.sps
        hi = min(x.size, (self.sym.size - self.guard) * m.sps + m.h.size)
        return lo, hi

    def _counted(self):
        sel = np.zeros(self.sym.size, dtype=bool)
        sel[self.guard:self.sym.size - self.guard] = True
        return sel

    # BER --------------------------------------------------------------------------------
    def measured_noise_var(self, p_in_dbm: float, blocks: int = 8, seed: int = 101) -> float:
        """Complex noise variance at the (normalised) decisions, measured: the noisy chain
        output minus the noise-free one over ``blocks`` noise realisations."""
        c = self.clean(p_in_dbm)
        sel = self._counted()
        rng = np.random.default_rng(seed)
        acc = 0.0
        for _ in range(blocks):
            zb = _frac(self._mf(self.run(p_in_dbm, rng)), c["idx"]) / c["gain"]
            acc += float(np.mean(np.abs(zb[sel] - c["z"][sel]) ** 2))
        return acc / blocks

    def semi_analytic(self, p_in_dbm, noise: str = "auto", blocks: int = 8) -> LinkResult:
        """BER at wanted input powers ``p_in_dbm`` (dBm); ``extra`` holds p_in_dbm,
        evm_db, gain_db (wanted-signal gain at each level) and noise_var per point.

        ``noise``: "propagate" carries the noise power through the stages (exact for linear
        chains and for one nonlinear stage; fast); "measure" takes the noise variance at the
        decisions from ``blocks`` noisy runs (:meth:`measured_noise_var`; needed when two
        nonlinear stages compress on the same strong signal, whose noise then adds
        coherently through its image); "auto" propagates with at most one nonlinear stage."""
        p = np.atleast_1d(np.asarray(p_in_dbm, dtype=float))
        if noise == "auto":
            n_nl = sum(isinstance(s, Nonlinear) for s in self.stages)
            noise = "propagate" if n_nl <= 1 else "measure"
        if noise not in ("propagate", "measure"):
            raise ValueError(f"noise={noise!r}: 'auto', 'propagate' or 'measure'")
        sel = self._counted()
        ber = np.empty(p.size)
        evm, gdb, nv = np.empty(p.size), np.empty(p.size), np.empty(p.size)
        for k, pk in enumerate(p):
            c = self.clean(pk)
            marg = self.modem.margins(c["z"], self.sym).reshape(self.sym.size, -1)[sel]
            nv[k] = (c["noise_var"] if noise == "propagate"
                     else self.measured_noise_var(pk, blocks))
            sig_r = np.sqrt(nv[k] / 2.0)  # per real dimension
            ber[k] = float(q_func(marg / sig_r).mean())
            evm[k], gdb[k] = c["evm_db"], c["gain_db"]
        e = self.ebn0_db(p)
        return LinkResult(e, ber, f"semi-analytic ({noise} noise)",
                          ber_theory(e, self.modem.kind), evm_db=float(evm[-1]),
                          extra={"p_in_dbm": p, "evm_db": evm, "gain_db": gdb,
                                 "noise_var": nv})

    def monte_carlo(self, p_in_dbm, min_errors: int = 200, max_bits: float = 2e6,
                    seed: int = 7) -> LinkResult:
        """Count errors with thermal noise run through every stage; the receiver keeps the
        timing and gain found on the noise-free output at each level."""
        p = np.atleast_1d(np.asarray(p_in_dbm, dtype=float))
        sel = self._counted()
        ref = self.bits.reshape(self.sym.size, -1)[sel].ravel()
        rng = np.random.default_rng(seed)
        errors = np.zeros(p.size, dtype=np.int64)
        nbits = np.zeros(p.size, dtype=np.int64)
        for k, pk in enumerate(p):
            c = self.clean(pk)
            while errors[k] < min_errors and nbits[k] < max_bits:
                zd = _frac(self._mf(self.run(pk, rng)), c["idx"]) / c["gain"]
                got = self.modem.demap(zd).reshape(self.sym.size, -1)[sel].ravel()
                errors[k] += int(np.count_nonzero(got != ref))
                nbits[k] += ref.size
        e = self.ebn0_db(p)
        return LinkResult(e, errors / np.maximum(nbits, 1), "Monte Carlo",
                          ber_theory(e, self.modem.kind), errors=errors, bits=nbits,
                          extra={"p_in_dbm": p})
