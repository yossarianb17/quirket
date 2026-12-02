"""BER tables over bands, symbol rates and carrier positions (M6 stage E1).

A band is described by its edges, a function giving the path's two-port over a frequency grid
(a ``Network``: a ``Circuit.sparams`` result, an envelope snapshot reduced to two ports, or a
cascade of measured files), and the receiving chain's noise figure. For each symbol rate the
carrier is put at the band centre and at each edge with the signal (``(1 + alpha) rs`` wide)
just inside the band, and the link is run semi-analytically. Each row gives the Eb/N0 that
reaches the target BER and splits its penalty against the ideal curve into filtering (ISI,
from a run with no noise figure) and noise figure.

If the network carries ``unknown`` (see ``Circuit.sparams(..., unknown_tol_db=...)``) and S21
is unknown anywhere on the channel grid, the row is marked ``unknown_data``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from quirket.comms.ber import Link, ber_theory
from quirket.comms.channel import network_channel
from quirket.comms.modem import Modem


@dataclass
class Band:
    lo: float
    hi: float
    network: Callable  # freqs (Hz) -> two-port Network (port 1 in, port 2 out)
    nf_db: float | Callable = 0.0  # scalar, or freqs -> dB

    def nf_at(self, f) -> float:
        nf = self.nf_db(np.atleast_1d(f)) if callable(self.nf_db) else self.nf_db
        return float(np.atleast_1d(nf)[0])


def band_carriers(lo: float, hi: float, rs: float, alpha: float = 0.35) -> dict[str, float]:
    """Carriers for a signal ``(1 + alpha) rs`` wide at the low edge, centre and high edge of
    the band ``lo``..``hi`` (Hz), the signal just inside the band."""
    occ = (1.0 + alpha) * rs
    if occ > hi - lo:
        raise ValueError(f"{rs:g} sym/s ({occ:g} Hz wide) does not fit in {hi - lo:g} Hz")
    return {"low edge": lo + occ / 2, "centre": (lo + hi) / 2, "high edge": hi - occ / 2}


def ideal_ebn0(target: float, kind: str = "qpsk") -> float:
    """Eb/N0 (dB) at which the ideal AWGN curve reaches ``target``."""
    e = np.arange(-5.0, 25.0, 0.01)
    return float(np.interp(np.log10(target), np.log10(ber_theory(e, kind))[::-1], e[::-1]))


def ber_table(bands: dict[str, Band], rates, modulation: str = "qpsk", alpha: float = 0.35,
              target: float = 1e-6, positions=("low edge", "centre", "high edge"),
              ebn0_db=None, n_sym: int = 4096, sps: int = 8, span: int = 24,
              pattern=15, n_grid: int = 241, curves: bool = False) -> list[dict]:
    """One row per band, rate and carrier position (rates that do not fit a band are skipped).

    Row keys: band, rate (sym/s), position, fc, nf_db, gain_db (|S21| at fc), evm_db
    (noise-free), ebn0_db (to reach ``target``), isi_loss_db, nf_loss_db, total_loss_db,
    delay_s (bulk delay of the path), unknown_data; with ``curves`` also ebn0 grid, ber and
    ber_isi (no noise figure)."""
    e = np.arange(0.0, 25.01, 0.25) if ebn0_db is None else np.asarray(ebn0_db, dtype=float)
    ideal = ideal_ebn0(target, modulation)
    rows = []
    for name, band in bands.items():
        for rs in np.atleast_1d(rates):
            rs = float(rs)
            try:
                carriers = band_carriers(band.lo, band.hi, rs, alpha)
            except ValueError:
                continue
            for pos in positions:
                fc = carriers[pos]
                half = max(1.5 * (1.0 + alpha) * rs, 20e6)
                f = np.linspace(fc - half, fc + half, n_grid)
                net = band.network(f)
                ch = network_channel(net, fc, name=f"{name} {pos}")
                nf = band.nf_at(fc)
                modem = Modem(modulation, sps=sps, alpha=alpha, span=span)
                full = Link(modem, rs, ch, nf_db=nf, n_sym=n_sym, pattern=pattern)
                isi = Link(modem, rs, ch, nf_db=0.0, n_sym=n_sym, pattern=pattern)
                rf_, ri = full.semi_analytic(e), isi.semi_analytic(e)
                unk = getattr(net, "unknown", None)
                row = {"band": name, "rate": rs, "position": pos, "fc": fc, "nf_db": nf,
                       "gain_db": float(20 * np.log10(abs(np.interp(fc, f, net.s[:, 1, 0])))),
                       "evm_db": rf_.evm_db, "ebn0_db": rf_.at_ber(target),
                       "isi_loss_db": ri.at_ber(target) - ideal,
                       "delay_s": ch.delay,
                       "unknown_data": bool(unk is not None and unk[:, 1, 0].any())}
                row["total_loss_db"] = row["ebn0_db"] - ideal
                row["nf_loss_db"] = row["total_loss_db"] - row["isi_loss_db"]
                if curves:
                    row.update(ebn0=e, ber=rf_.ber, ber_isi=ri.ber)
                rows.append(row)
    return rows


def format_table(rows) -> str:
    """Plain-text table of :func:`ber_table` rows."""
    head = (f"{'band':10s} {'rate':>9s} {'position':10s} {'NF':>6s} {'EVM':>7s} {'Eb/N0':>7s}"
            f" {'ISI':>6s} {'total':>6s}")
    out = [head]
    for r in rows:
        flag = "  (unknown data)" if r["unknown_data"] else ""
        out.append(f"{r['band']:10s} {r['rate'] / 1e6:6.1f} M/s {r['position']:10s}"
                   f" {r['nf_db']:6.2f} {r['evm_db']:7.1f} {r['ebn0_db']:7.2f}"
                   f" {r['isi_loss_db']:6.2f} {r['total_loss_db']:6.2f}{flag}")
    return "\n".join(out)
