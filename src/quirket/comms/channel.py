"""Complex-baseband channels from RF responses.

A :class:`Channel` holds a complex transfer function sampled over frequency (for a board, S21
of the path, so its 50 ohm source and load are part of it) and filters a baseband waveform
centred on a carrier ``fc`` with it, in the frequency domain. Between grid points the response
is interpolated after the bulk delay is taken out, so a long line does not alias the phase.
Outside the grid the edge value is held; keep the grid wider than the sample rate.
"""

from __future__ import annotations

import numpy as np


class Channel:
    """Linear channel H(f) around ``fc``: ``apply(x, fs)`` filters complex baseband ``x``."""

    def __init__(self, f, h, fc: float = 0.0, name: str = ""):
        f = np.asarray(f, dtype=float)
        h = np.asarray(h, dtype=complex)
        if f.ndim != 1 or f.shape != h.shape or f.size < 2:
            raise ValueError("f and h must be 1-D arrays of the same length (at least 2)")
        order = np.argsort(f)
        self.f, self.h, self.fc, self.name = f[order], h[order], float(fc), name
        # bulk delay: least-squares phase slope over the grid (weighted by |H|)
        ph = np.unwrap(np.angle(self.h))
        w = np.abs(self.h) + 1e-30
        fm = np.average(self.f, weights=w)
        slope = np.sum(w * (self.f - fm) * (ph - np.average(ph, weights=w))) / np.sum(
            w * (self.f - fm) ** 2)
        self.delay = float(-slope / (2.0 * np.pi))
        self._flat = self.h * np.exp(2j * np.pi * self.f * self.delay)

    @classmethod
    def ideal(cls, gain: complex = 1.0, delay: float = 0.0, fc: float = 0.0):
        """Flat gain and a pure delay (any delay, not limited to whole samples)."""
        ch = cls(np.array([-1e15, 1e15]) + fc, np.full(2, complex(gain)), fc, "ideal")
        ch.delay = float(delay)
        ch._flat = np.full(2, complex(gain) * np.exp(2j * np.pi * fc * delay))
        return ch

    def response(self, f_bb) -> np.ndarray:
        """H at baseband frequencies ``f_bb`` (Hz from the carrier)."""
        f = self.fc + np.asarray(f_bb, dtype=float)
        hf = np.interp(f, self.f, self._flat.real) + 1j * np.interp(f, self.f, self._flat.imag)
        return hf * np.exp(-2j * np.pi * f * self.delay)

    def pad(self, fs: float) -> int:
        """Zero samples appended before filtering (delay plus ringing)."""
        return int(np.ceil(abs(self.delay) * fs)) * 2 + 512

    def apply(self, x, fs: float, pad: int | None = None) -> np.ndarray:
        """Filter ``x`` (complex baseband at ``fs``); returns ``len(x) + pad`` samples."""
        x = np.asarray(x, dtype=complex)
        n_out = x.size + (self.pad(fs) if pad is None else pad)
        n = 1 << int(np.ceil(np.log2(n_out)))
        hf = self.response(np.fft.fftfreq(n, 1.0 / fs))
        return np.fft.ifft(np.fft.fft(x, n) * hf)[:n_out]

    def __repr__(self):
        return f"Channel({self.name!r}, fc={self.fc:g} Hz, {self.f.size} points)"


def network_channel(net, fc: float, i: int = 1, j: int = 0, name: str = "") -> Channel:
    """Channel from S_ij (port ``j`` to port ``i``) of a Network, carrier ``fc``."""
    return Channel(net.f, net.s[:, i, j], fc, name or getattr(net, "name", ""))


class Switched:
    """A channel whose response changes with time: at each output sample, the output of the
    channel of the state then in force (quasi-static: each state's filter has run on the whole
    input, so ringing that started in an earlier state is not carried over)."""

    def __init__(self, channels, state_of_t, t0: float = 0.0, noise_state: int = -1):
        self.channels = list(channels)
        self.noise_state = int(noise_state)
        self.state_of_t = state_of_t
        self.t0 = float(t0)
        self.fc = self.channels[0].fc
        self.delay = max(c.delay for c in self.channels)

    def pad(self, fs):
        return max(c.pad(fs) for c in self.channels)

    def response(self, f_bb):
        """Response of state ``noise_state`` (default the last): the one the semi-analytic
        noise is referred through (pick the state the receiver is synchronised in)."""
        return self.channels[self.noise_state].response(f_bb)

    def apply(self, x, fs, pad=None):
        pad = self.pad(fs) if pad is None else pad
        t = self.t0 + np.arange(np.asarray(x).size + pad) / fs
        idx = np.asarray(self.state_of_t(t), dtype=int)
        y = np.zeros(t.size, dtype=complex)
        for k in np.unique(idx):
            sel = idx == k
            y[sel] = self.channels[k].apply(x, fs, pad)[sel]
        return y


def switched(channels, state_of_t, t0: float = 0.0, noise_state: int = -1) -> Switched:
    return Switched(channels, state_of_t, t0, noise_state)
