"""Blocking: how a strong out-of-band signal raises the sensitivity of a receive chain
(M6 stage C1).

Two orders of the same synthetic parts, with a CW blocker 300 MHz above a 1.8 GHz QPSK carrier
(5 Msym/s):

- LNA first: limiter, LNA, band-pass, receiver (the band-pass protects only the receiver);
- preselector first: limiter, band-pass, LNA, receiver (the filter's loss adds to the noise
  figure, but the LNA never sees the blocker).

Parts: limiter (0.3 dB loss, holds +11.5 dBm), LNA (20 dB, NF 1.5 dB, OIP3 +30 dBm, P1dB
+18 dBm), the 3rd-order Chebyshev band-pass of ``comms_ber.py`` (as a circuit; its loss is its
noise figure), receiver (30 dB, NF 8 dB, OIP3 +20 dBm, P1dB +10 dBm). For each blocker level
the script finds the wanted input power that gives BER 1e-5 (semi-analytic) and prints it, with
one Monte Carlo check at BER 1e-3. Every part is synthetic: no board design data.

Usage: python examples/blocking_ber.py [plot.png]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from comms_ber import FC, bandpass

from quirket.comms import ChainLink, Interferer, Modem, NoiseSource, network_channel
from quirket.comms.noise import available_gain_db
from quirket.rf import Compression, Limiter

RS, OFFSET, TARGET = 5e6, 300e6, 1e-5
SPS = int(np.ceil(2 * (3 * OFFSET + RS) / RS))  # same sampling (and noise) with and without


def chains():
    f = np.linspace(FC - 1.5e9, FC + 1.5e9, 6001)
    bpf = bandpass(f)
    filt = network_channel(bpf, FC, name="band-pass")
    il = float(-np.interp(FC, f, available_gain_db(bpf)))
    lim = Limiter(0.3, 11.5, name="limiter")
    lna = Compression(20.0, oip3_dbm=30.0, p1db_dbm=18.0, name="LNA")
    rx = Compression(30.0, oip3_dbm=20.0, p1db_dbm=10.0, name="receiver")
    return {
        "LNA first": [lim, NoiseSource(1.5), lna, NoiseSource(il), filt, NoiseSource(8.0), rx],
        "preselector first": [lim, NoiseSource(il), filt, NoiseSource(1.5), lna,
                              NoiseSource(8.0), rx],
    }, filt


def sensitivity(stages, blocker_dbm):
    """Wanted input (dBm) for BER = TARGET, and the ChainLink. The crossing is bracketed with
    propagated noise (fast), then found with measured noise at three levels around it (two
    stages compress on a strong blocker, so measured noise is the one to trust)."""
    intf = [] if blocker_dbm is None else [Interferer(OFFSET, blocker_dbm)]
    cl = ChainLink(Modem("qpsk", sps=8, span=48), RS, stages, intf, n_sym=512, sps=SPS)
    e = np.arange(6.0, 40.0, 1.0)
    e0 = cl.semi_analytic(cl.p_in_dbm(e), noise="propagate").at_ber(TARGET)
    e = e0 + np.array([-1.0, 0.0, 1.0, 2.0])
    r = cl.semi_analytic(cl.p_in_dbm(e), noise="measure", blocks=4)
    return float(cl.p_in_dbm(r.at_ber(TARGET))), cl


def main(png=None):
    designs, filt = chains()
    rej = -20 * np.log10(abs(filt.response(np.array([OFFSET]))[0]))
    print(f"band-pass rejection at +{OFFSET / 1e6:.0f} MHz: {rej:.1f} dB")
    levels = np.arange(-40.0, 15.1, 5.0)
    curves = {}
    for name, st in designs.items():
        s0, _ = sensitivity(st, None)
        s = np.array([sensitivity(st, b)[0] for b in levels])
        curves[name] = (s0, s)
        print(f"\n{name}: sensitivity at BER {TARGET:g} with no blocker {s0:.1f} dBm")
        print("  blocker (dBm)  sensitivity (dBm)  desense (dB)")
        for b, v in zip(levels, s, strict=True):
            print(f"  {b:12.0f}  {v:17.1f}  {v - s0:12.1f}")
    # one Monte Carlo point: LNA first, blocker at +10 dBm, where the semi-analytic BER is 1e-3
    _, cl = sensitivity(designs["LNA first"], 10.0)
    e = np.arange(12.0, 24.0, 0.5)
    p = float(cl.p_in_dbm(cl.semi_analytic(cl.p_in_dbm(e), blocks=4).at_ber(1e-3)))
    sa = cl.semi_analytic([p], blocks=4).ber[0]
    mc = cl.monte_carlo([p], min_errors=200)
    print(f"\nMonte Carlo check, LNA first, blocker +10 dBm, wanted {p:.1f} dBm: "
          f"BER {mc.ber[0]:.2e} ({mc.errors[0]} errors), semi-analytic {sa:.2e}")
    if png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(6.5, 4.2))
        for name, (s0, s) in curves.items():
            ax.plot(levels, s, "o-", label=f"{name} (no blocker {s0:.1f} dBm)")
        ax.set_xlabel(f"CW blocker at +{OFFSET / 1e6:.0f} MHz (dBm)")
        ax.set_ylabel(f"sensitivity at BER {TARGET:g} (dBm)")
        ax.set_title("Blocking: QPSK 5 Msym/s at 1.8 GHz, synthetic parts")
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(png, dpi=120)
        print("plot:", png)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
