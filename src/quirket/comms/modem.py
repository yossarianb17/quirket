"""Bit patterns, BPSK / QPSK mapping (Gray) and root-raised-cosine pulses.

Discrete-time conventions (used by :mod:`quirket.comms.ber`): a waveform ``x`` is complex
baseband in sqrt(watts) at ``fs`` samples per second, so its power is ``mean(|x|^2)`` and a
complex white noise of variance ``s2`` per sample has the one-sided passband density
``N0 = s2 / fs`` (W/Hz). The RRC pulse has unit energy (sum of squares 1), so a unit-energy
symbol stream through the transmit and matched filters gives unit-amplitude decision samples.
"""

from __future__ import annotations

from typing import ClassVar

import numpy as np
from scipy.signal import fftconvolve

# ITU-T O.150 polynomials x^a + x^b + 1
PRBS_TAPS = {7: (7, 6), 9: (9, 5), 11: (11, 9), 15: (15, 14), 20: (20, 3), 23: (23, 18),
             31: (31, 28)}


def prbs(order: int, n: int, seed: int | None = None) -> np.ndarray:
    """``n`` bits of the PRBS of ``order`` (7, 9, 11, 15, 20, 23, 31), as uint8."""
    if order not in PRBS_TAPS:
        raise ValueError(f"PRBS order {order} not in {sorted(PRBS_TAPS)}")
    a, b = PRBS_TAPS[order]
    out = np.empty(n + a, dtype=np.uint8)
    state = (seed if seed else (1 << a) - 1) & ((1 << a) - 1)
    if state == 0:
        raise ValueError("PRBS seed must be non-zero")
    out[:a] = [(state >> k) & 1 for k in range(a)]
    # b[k] = b[k-a] xor b[k-b]: vectorised in blocks of (a - b), the shortest recursion lag
    k, step = a, max(a - b, 1)
    while k < n + a:
        m = min(step, n + a - k)
        out[k:k + m] = out[k - a:k - a + m] ^ out[k - b:k - b + m]
        k += m
    return out[a:]


def bits(n: int, pattern: str | int = "random", seed: int = 1) -> np.ndarray:
    """``n`` bits: ``"random"`` (numpy generator, ``seed``) or a PRBS order such as 15."""
    if pattern == "random":
        return np.random.default_rng(seed).integers(0, 2, n, dtype=np.uint8)
    order = int(str(pattern).lower().removeprefix("prbs"))
    return prbs(order, n, seed)


def rrc(alpha: float, sps: int, span: int) -> np.ndarray:
    """Root-raised-cosine taps, ``span`` symbols long at ``sps`` samples per symbol, unit energy."""
    t = np.arange(-span * sps // 2, span * sps // 2 + 1) / sps
    h = np.empty(t.size)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 + alpha * (4.0 / np.pi - 1.0)
        elif alpha > 0 and abs(abs(ti) - 1.0 / (4.0 * alpha)) < 1e-9:
            h[i] = alpha / np.sqrt(2.0) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha))
                                           + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
        else:
            h[i] = (np.sin(np.pi * ti * (1 - alpha)) + 4 * alpha * ti
                    * np.cos(np.pi * ti * (1 + alpha))) / (np.pi * ti * (1 - (4 * alpha * ti) ** 2))
    return h / np.sqrt(np.sum(h ** 2))


class Modem:
    """BPSK or Gray QPSK with RRC shaping: unit average symbol energy."""

    BPS: ClassVar[dict[str, int]] = {"bpsk": 1, "qpsk": 2}

    def __init__(self, kind: str = "qpsk", sps: int = 16, alpha: float = 0.35, span: int = 24):
        kind = kind.lower()
        if kind not in self.BPS:
            raise ValueError(f"modulation {kind!r}: one of {sorted(self.BPS)}")
        self.kind, self.sps, self.alpha, self.span = kind, int(sps), float(alpha), int(span)
        self.bps = self.BPS[kind]
        self.h = rrc(self.alpha, self.sps, self.span)

    def map(self, b) -> np.ndarray:
        b = np.asarray(b, dtype=np.int8)
        if self.kind == "bpsk":
            return (1.0 - 2.0 * b).astype(complex)
        b = b[: b.size // 2 * 2].reshape(-1, 2)
        return ((1.0 - 2.0 * b[:, 0]) + 1j * (1.0 - 2.0 * b[:, 1])) / np.sqrt(2.0)

    def demap(self, z) -> np.ndarray:
        z = np.asarray(z)
        if self.kind == "bpsk":
            return (z.real < 0).astype(np.uint8)
        return np.stack([(z.real < 0), (z.imag < 0)], axis=1).astype(np.uint8).ravel()

    def margins(self, z, sym) -> np.ndarray:
        """Distance of each bit's decision variable from its threshold, signed so that a
        positive margin is a correct decision (per bit, the order of :meth:`demap`)."""
        z, sym = np.asarray(z), np.asarray(sym)
        if self.kind == "bpsk":
            return z.real * np.sign(sym.real)
        return np.stack([z.real * np.sign(sym.real), z.imag * np.sign(sym.imag)], axis=1).ravel()

    def bit_amplitude(self) -> float:
        """Noise-free margin of one bit at unit symbol energy (1 for BPSK, 1/sqrt 2 for QPSK)."""
        return 1.0 if self.kind == "bpsk" else 1.0 / np.sqrt(2.0)

    def modulate(self, sym) -> np.ndarray:
        """Shaped waveform: symbols at every ``sps``-th sample through the RRC, length
        ``len(sym) * sps + len(h) - 1``. Symbol k peaks at sample ``k * sps + (len(h)-1)/2``."""
        up = np.zeros(len(sym) * self.sps, dtype=complex)
        up[:: self.sps] = sym
        return fftconvolve(up, self.h)

    def matched(self, y) -> np.ndarray:
        return fftconvolve(y, self.h[::-1].conj())
