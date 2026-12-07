"""Qorvo RF switch models.

QPC6044: Qorvo datasheet "QPC6044 5 MHz to 6 GHz Absorptive High Isolation SP4T Switch",
Rev. J, May 18, 2022. Model notes: vault/Milestones/M7-app/Decisions/App - components.md.
"""

from __future__ import annotations

import numpy as np

from quirket.core.block import RF, Analog, Digital, Param
from quirket.rf.blocks import SPnT
from quirket.rf.network import Network

# Electrical specifications, p. 2 (typ; VDD 3-5 V, 25 C, 50 ohm)
QPC6044_F = np.array([450, 900, 2100, 2600, 4000, 6000]) * 1e6
QPC6044_IL = [0.87, 0.91, 0.98, 1.00, 1.05, 1.20]  # RFC to RFx, dB
QPC6044_ISO_C = [66, 61, 54, 52, 48.5, 45.5]  # RFC to RFx (off throws), dB
QPC6044_ISO_X = [62, 57, 50, 48, 45, 42]  # RFx to RFx, dB
QPC6044_RL_ON = [26, 25, 26, 27, 30, 20]  # active throw, dB
QPC6044_RL_OFF = [32, 28, 23, 22, 20, 15]  # terminated (off) throws, dB
# 2-pin control truth table, p. 3 (V3 grounded): (V1, V2) -> RFx
QPC6044_TABLE = {(1, 0): 1, (0, 1): 2, (1, 1): 3, (0, 0): 4}


def qpc6044_state(on: int, f) -> Network:
    """5-port S of the QPC6044 (port 1 RFC, ports 2-5 RF1-RF4) with throw ``on`` active.

    Magnitudes from the p. 2 tables, interpolated linearly in dB over frequency and held flat
    outside 450 MHz to 6 GHz. Qorvo publishes no phase: transmission phase 0 and the on path's
    reflections in quadrature are assumptions (confirmed: no). Isolation and off-port
    reflections are scaled down together where needed to keep S passive (largest singular
    value 1); at the table frequencies that changes no entry by more than 0.01 dB.
    """
    f = np.atleast_1d(np.asarray(f, dtype=float))
    s = np.zeros((f.size, 5, 5), dtype=complex)
    for k, fr in enumerate(f):
        def mag(tab, fr=fr):
            return 10 ** (-np.interp(fr, QPC6044_F, tab) / 20)

        t, g = mag(QPC6044_IL), mag(QPC6044_RL_ON)
        path = np.zeros((5, 5), complex)
        rest = np.full((5, 5), mag(QPC6044_ISO_X), complex)
        rest[0, :] = rest[:, 0] = mag(QPC6044_ISO_C)
        for p in range(1, 5):
            rest[p, p] = mag(QPC6044_RL_OFF)
        for a in (0, on):
            for b in (0, on):
                rest[a, b] = 0.0
        path[0, 0] = path[on, on] = 1j * g
        path[0, on] = path[on, 0] = t

        def sv(a, path=path, rest=rest):
            return np.linalg.svd(path + a * rest, compute_uv=False)[0]

        lo, hi = 0.0, 1.0
        if sv(1.0) > 1.0:
            for _ in range(50):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if sv(mid) <= 1.0 else (lo, mid)
        else:
            lo = 1.0
        s[k] = path + lo * rest
    return Network(f, s, 50.0, name=f"QPC6044 RF{on}")


# the operating range, p. 2, with the table frequencies on the grid so they are exact
QPC6044_GRID = np.union1d(np.linspace(5e6, 6e9, 241), QPC6044_F)
_STATES: dict[int, Network] = {}


def qpc6044_states() -> dict[int, Network]:
    if not _STATES:
        _STATES.update({k: qpc6044_state(k, QPC6044_GRID) for k in range(1, 5)})
    return _STATES


class QPC6044(SPnT):
    """Qorvo QPC6044 absorptive SP4T, 2-pin control (V3 grounded), QFN-24 pad numbers (p. 9).

    S per state from :func:`qpc6044_state`; switching time 150 ns typ (50 % control to 10/90 %
    RF, p. 3). Controls are logic inputs (VIL 0.63 V max, VIH 1.1 V min, p. 3). With VDD (16)
    on a net, the switch is unpowered (every throw off) below 2.7 V, the bottom of its VDD
    range (p. 3). V3 (19), VSS (20) and the supply current (100 uA) are not modelled.
    """

    rfc = RF(number="22")
    rf1 = RF(number="14")
    rf2 = RF(number="11")
    rf3 = RF(number="8")
    rf4 = RF(number="5")
    c1 = Digital(number="17")
    c2 = Digital(number="18")
    vdd = Analog(number="16")
    vdd_min = Param(2.7, "V", "VDD min, 2.7-5.5 V (Rev. J p. 3)")

    def __init__(self, name, **kw):
        kw.setdefault("t_switch", 150e-9)
        kw.setdefault("il_db", 0.87)
        kw.setdefault("iso_db", 62.0)
        kw.setdefault("rl_db", 26.0)
        super().__init__(name, throws=4, controls=2, table=QPC6044_TABLE,
                         states=qpc6044_states(), **kw)
