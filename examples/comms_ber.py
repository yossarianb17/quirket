"""BER of a QPSK link through a synthetic RF front end (M6 stage E1).

Chain: a 15 dB amplifier with a 2 dB noise figure, then a lumped 3rd-order Chebyshev
band-pass at 1.8 GHz (60 MHz wide, resonator Q 150), then a receiver with a 6 dB noise figure. The band-pass is built
as a circuit and its S21 is the channel; its noise figure is its loss (passive). QPSK, RRC
alpha 0.35, at 5 and 20 Msym/s, centred and near the filter edge. The plot shows BER against
Eb/N0 at the antenna (N0 = k 290 K) next to the ideal curve, by the semi-analytic method, with
a Monte Carlo point.

Every part here is synthetic: no board design data.

Usage: python examples/comms_ber.py [plot.png]
"""

from __future__ import annotations

import sys

import numpy as np

from quirket import Circuit
from quirket.blocks import Capacitor, Inductor, Resistor
from quirket.comms import (
    Link,
    Modem,
    available_gain_db,
    ber_theory,
    cascade,
    network_channel,
)
from quirket.rf import Network

FC = 1.8e9


def bandpass(freqs, bw=60e6, q=150.0) -> Network:
    """3rd-order 0.1 dB Chebyshev band-pass at FC, ``bw`` wide, 50 ohm: shunt LC, series LC,
    shunt LC from the low-pass prototype (g = 1.0316, 1.1474, 1.0316), with resonator Q ``q``
    (a series resistance in each inductor)."""
    w0, fbw, z0 = 2 * np.pi * FC, bw / FC, 50.0
    g1, g2 = 1.0316, 1.1474
    c = Circuit("bpf")
    for k, n in enumerate(("IN", "OUT")):
        lsh = fbw * z0 / (w0 * g1)
        c.add(Inductor(f"LS{k}", n, f"{n}_r", lsh))
        c.add(Resistor(f"RS{k}", f"{n}_r", "GND", w0 * lsh / q))
        c.add(Capacitor(f"CS{k}", n, "GND", g1 / (fbw * w0 * z0)))
    lse = g2 * z0 / (fbw * w0)
    c.add(Inductor("LM", "IN", "M1", lse))
    c.add(Resistor("RM", "M1", "M2", w0 * lse / q))
    c.add(Capacitor("CM", "M2", "OUT", fbw / (w0 * g2 * z0)))
    return c.sparams(freqs, ["IN", "OUT"])


def main(png=None):
    rows = []
    curves = {}
    e = np.arange(0.0, 20.01, 0.25)
    for rs in (5e6, 20e6):
        for fc in (FC, FC + 15e6):  # centre, and near the upper edge
            f = np.linspace(fc - 60e6, fc + 60e6, 401)
            bpf = bandpass(f)
            amp_gain = 10 ** (15 / 20)
            s = bpf.s.copy()
            s[:, 1, 0] *= amp_gain  # amplifier (matched, unilateral) in front of the filter
            ch = network_channel(Network(f, s), fc)
            _, nf = cascade([(15.0, 2.0),
                             (available_gain_db(bpf), -available_gain_db(bpf)),
                             (0.0, 6.0)])
            nf_c = float(np.interp(fc, f, nf))
            sps = 16 if rs <= 5e6 else 8
            link = Link(Modem("qpsk", sps=sps), rs, ch, nf_db=nf_c, n_sym=4096, pattern=15)
            r = link.semi_analytic(e)
            isi = Link(Modem("qpsk", sps=sps), rs, ch, nf_db=0.0, n_sym=4096,
                       pattern=15).semi_analytic(e)
            ideal = float(np.interp(-6, np.log10(ber_theory(e))[::-1], e[::-1]))
            rows.append((rs, fc, nf_c, r.evm_db, isi.at_ber(1e-6) - ideal,
                         r.at_ber(1e-6) - ideal))
            curves[(rs, fc)] = r.ber
            if rs == 5e6 and fc == FC:
                e_mc = round(r.at_ber(1e-3) * 4) / 4
                mc = link.monte_carlo([e_mc], min_errors=300)
                curves["mc"] = (e_mc, mc.ber[0])
    print("rate      carrier       NF    EVM    ISI loss  total loss at BER 1e-6")
    for rs, fc, nf, evm, li, lt in rows:
        print(f"{rs/1e6:3.0f} Msym/s {fc/1e9:.4f} GHz {nf:5.2f} dB {evm:6.1f} dB {li:5.2f} dB"
              f" {lt:6.2f} dB")
    if png:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.semilogy(e, ber_theory(e), "k--", label="ideal QPSK on AWGN")
        for (rs, fc), ber in ((k, v) for k, v in curves.items() if k != "mc"):
            ax.semilogy(e, ber, label=f"{rs/1e6:.0f} Msym/s at {fc/1e9:.3f} GHz")
        ax.semilogy(*curves["mc"], "ko", label="Monte Carlo point")
        ax.set_ylim(1e-9, 0.5)
        ax.grid(True, which="both", alpha=0.3)
        ax.set_xlabel("Eb/N0 at the antenna, N0 = k 290 K (dB)")
        ax.set_ylabel("BER")
        ax.legend(fontsize=8)
        fig.tight_layout()
        fig.savefig(png, dpi=120)
    return rows


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
