"""Rational fits of sampled frequency responses (vector fitting), for envelope dynamics (B3).

Decision: vault/Milestones/M6-rf/Decisions/RF - envelope.md.

Responses are functions of the envelope variable ``s = j Omega`` (Omega: angular frequency
offset from the carrier), so poles are single complex numbers, not conjugate pairs:

    f_i(s) ~ d_i + sum_k r_ik / (s - a_k)

with poles ``a_k`` shared by every response (Gustavsen and Semlyen, 1999, with the fast QR
form of Deschrijver et al., 2008, and the pole flip that keeps every pole stable).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class RationalFit:
    poles: np.ndarray  # (K,) complex, Re < 0
    residues: np.ndarray  # (N, K)
    d: np.ndarray  # (N,)
    rms_rel: float  # largest over responses of rms error / max |f_i| on the fit grid

    def __call__(self, s):
        s = np.atleast_1d(np.asarray(s, dtype=complex))
        phi = 1.0 / (s[:, None] - self.poles[None, :])
        return self.d[None, :] + phi @ self.residues.T  # (len(s), N)


def _phi(s, poles):
    return 1.0 / (s[:, None] - poles[None, :])


def residues_for(s, f, poles, weight=None):
    """Least-squares residues and constants for fixed ``poles``: f (M, N) at s (M,)."""
    s = np.asarray(s, dtype=complex)
    f = np.asarray(f, dtype=complex)
    a = np.hstack([_phi(s, poles), np.ones((s.size, 1))])
    w = np.ones(f.shape[1]) if weight is None else weight
    res = np.empty((f.shape[1], poles.size), dtype=complex)
    d = np.empty(f.shape[1], dtype=complex)
    q, r = np.linalg.qr(a)
    for i in range(f.shape[1]):
        x = np.linalg.solve(r, q.conj().T @ (f[:, i] * w[i])) / w[i]
        res[i], d[i] = x[:-1], x[-1]
    return res, d


def _errors(s, f, poles, res, d):
    model = d[None, :] + _phi(s, poles) @ res.T
    scale = np.maximum(np.max(np.abs(f), axis=0), 1e-300)
    return np.sqrt(np.mean(np.abs(model - f) ** 2, axis=0)) / scale


def vector_fit(s, f, n_poles: int, iters: int = 12) -> RationalFit:
    """Fit responses ``f`` (M samples, N responses) at ``s = j Omega`` with ``n_poles``
    shared stable poles."""
    s = np.asarray(s, dtype=complex)
    f = np.asarray(f, dtype=complex)
    if f.ndim == 1:
        f = f[:, None]
    om = np.abs(s.imag)
    wmax = max(float(np.max(om)), 1e-30)
    w_lo, w_hi = float(np.min(s.imag)), float(np.max(s.imag))
    beta = np.linspace(w_lo, w_hi, n_poles)
    poles = -0.02 * wmax + 1j * beta
    scale = 1.0 / np.maximum(np.max(np.abs(f), axis=0), 1e-300)
    fs = f * scale[None, :]
    m, k = s.size, n_poles
    for _ in range(iters):
        phi = _phi(s, poles)
        # f sigma ~ sum r_k / (s - a_k) + d with sigma = 1 + sum c_k / (s - a_k): per response
        # the QR of [phi, 1, -f phi] leaves, in its last k rows, equations in c alone
        rows, rhs = [], []
        for i in range(fs.shape[1]):
            a = np.hstack([phi, np.ones((m, 1)), -fs[:, i:i + 1] * phi])
            q, r = np.linalg.qr(a)
            rows.append(r[k + 1:2 * k + 1, k + 1:])
            rhs.append((q.conj().T @ fs[:, i])[k + 1:2 * k + 1])
        rr = np.vstack(rows)
        c = np.linalg.lstsq(rr, np.concatenate(rhs), rcond=None)[0]
        new = np.linalg.eigvals(np.diag(poles) - np.outer(np.ones(k), c))
        new = np.where(new.real > 0, -new.real + 1j * new.imag, new)
        new = np.where(new.real > -1e-6 * wmax, -1e-6 * wmax + 1j * new.imag, new)
        poles = new
    res, d = residues_for(s, f, poles)
    err = _errors(s, f, poles, res, d)
    return RationalFit(poles, res, d, float(np.max(err)))


def fit_auto(s, f, tol: float = 1e-4, max_poles: int = 48) -> RationalFit:
    """Fewest poles (from 2, step 2) whose fit error is below ``tol`` (rms / max per response);
    a constant response gets no poles."""
    f = np.asarray(f, dtype=complex)
    if f.ndim == 1:
        f = f[:, None]
    scale = np.maximum(np.max(np.abs(f), axis=0), 1e-300)
    spread = np.max(np.max(np.abs(f - f[:1]), axis=0) / scale)
    if spread <= tol:
        return RationalFit(np.zeros(0, complex), np.zeros((f.shape[1], 0), complex),
                           f.mean(axis=0), float(spread))
    best = None
    for n in range(2, max_poles + 1, 2):
        fit = vector_fit(s, f, n)
        if best is None or fit.rms_rel < best.rms_rel:
            best = fit
        if fit.rms_rel <= tol:
            return fit
    return best
