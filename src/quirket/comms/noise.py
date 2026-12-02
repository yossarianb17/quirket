"""Thermal noise from noise figure: available gain, passive noise figure, Friis cascade.

All at the standard reference temperature T0 = 290 K. A passive network at T0, driven from its
reference impedance, has noise factor F = 1 / G_av (G_av its available gain). Friis:
F = F1 + (F2 - 1) / G1 + (F3 - 1) / (G1 G2) + ... with available gains.
"""

from __future__ import annotations

import numpy as np

K_B = 1.380649e-23  # J/K
T0 = 290.0  # K


def available_gain_db(net, i: int = 1, j: int = 0) -> np.ndarray:
    """Available gain (dB) from port ``j`` to port ``i`` of a two-port (or the (i, j) pair of a
    multiport with the other ports terminated), source at the reference impedance:
    |S_ij|^2 / (1 - |S_ii|^2)."""
    s = net.s
    g = np.abs(s[:, i, j]) ** 2 / np.maximum(1.0 - np.abs(s[:, i, i]) ** 2, 1e-30)
    return 10.0 * np.log10(np.maximum(g, 1e-300))


def passive_nf_db(net, i: int = 1, j: int = 0) -> np.ndarray:
    """Noise figure (dB) of a passive network at T0: minus its available gain."""
    return -available_gain_db(net, i, j)


def cascade(stages) -> tuple[np.ndarray, np.ndarray]:
    """Friis cascade of ``stages`` = [(gain_db, nf_db), ...] (scalars or arrays, input first).
    Returns (total gain dB, total noise figure dB)."""
    g_tot = 1.0
    f_tot = None
    for gain_db, nf_db in stages:
        f = 10.0 ** (np.asarray(nf_db, dtype=float) / 10.0)
        f_tot = f if f_tot is None else f_tot + (f - 1.0) / g_tot
        g_tot = g_tot * 10.0 ** (np.asarray(gain_db, dtype=float) / 10.0)
    if f_tot is None:
        raise ValueError("no stages")
    return 10.0 * np.log10(g_tot), 10.0 * np.log10(f_tot)


def n0_from_nf(nf_db, t_source: float = T0) -> float:
    """Input-referred noise density (W/Hz): k (T_source + (F - 1) T0)."""
    f = 10.0 ** (np.asarray(nf_db, dtype=float) / 10.0)
    return K_B * (t_source + (f - 1.0) * T0)
