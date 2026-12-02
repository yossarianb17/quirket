"""Leakage and BER of a switched band selector (M6 stages B1 and E1), synthetic.

Antenna -> SP2T -> one of two band-pass filters -> SP2T -> receiver, the band chosen by a
logic line (band 1 until 2 us, band 2 after). Filter 1 is a lumped circuit, known at every
frequency. Filter 2 stands in for a vendor Touchstone file that stops at 2.5 GHz: its S is
computed only up to there and extended with ``Network.extended`` (edge held), so any result
that depends on it above 2.5 GHz is reported as unknown rather than taken from the held value.

Prints (1) the leakage matrix: |S21| of the selector in each band state for test tones at
0.9, 1.8 and 3.2 GHz, and (2) a BER table: QPSK through each selected path at the band centre
and edges, with a 3 dB receiver noise figure, against the ideal curve.

Every part here is synthetic: no board design data.

Usage: python examples/band_select_ber.py
"""

from __future__ import annotations

import numpy as np

from quirket import Block, Circuit, Digital
from quirket.blocks import Capacitor, Inductor
from quirket.comms import Band, ber_table, format_table
from quirket.rf.blocks import RFLoad, RFSource, SParams, SPnT

TONES = {"0.9 GHz": 0.9e9, "1.8 GHz": 1.8e9, "3.2 GHz": 3.2e9}
BANDS = {"band 1": (0.88e9, 0.92e9), "band 2": (1.75e9, 1.85e9)}
STATES = {"band 1": 1.5e-6, "band 2": 3.5e-6}


class Selector(Block):
    band = Digital(out=True)

    async def process(self):
        self.band.set(0)
        await self.delay(2e-6)
        self.band.set(1)


def band_pass(c, tag, a, b, f0, l_series, l_shunt):
    """Series LC, shunt LC, series LC, all resonant at f0."""
    w2 = (2 * np.pi * f0) ** 2
    m1, m2, m3 = f"{tag}_1", f"{tag}_2", f"{tag}_3"
    c.add(Inductor(f"{tag}_LS1", a, m1, l_series))
    c.add(Capacitor(f"{tag}_CS1", m1, m2, 1 / (w2 * l_series)))
    c.add(Inductor(f"{tag}_LP", m2, "GND", l_shunt))
    c.add(Capacitor(f"{tag}_CP", m2, "GND", 1 / (w2 * l_shunt)))
    c.add(Inductor(f"{tag}_LS2", m2, m3, l_series))
    c.add(Capacitor(f"{tag}_CS2", m3, b, 1 / (w2 * l_series)))


def filter2_file(f_max=2.5e9):
    """Filter 2 'as measured': S computed from 0.3 GHz to f_max only, then extended."""
    c = Circuit("f2")
    band_pass(c, "F", "IN", "OUT", 1.8e9, 120e-9, 0.5e-9)
    net = c.sparams(np.linspace(0.3e9, f_max, 221), ["IN", "OUT"])
    net.name = "filter 2 (data to 2.5 GHz)"
    return net.extended(f_hi=8e9)


def selector():
    c = Circuit("band_select")
    c.add(Selector("MCU", band="BAND"))
    c.add(RFSource("ANT", out="ANT", f=list(TONES.values()), p_dbm=-30.0))
    for name, rfc, a, b in (("SW1", "ANT", "F1_IN", "F2_IN"), ("SW2", "RX", "F1_OUT", "F2_OUT")):
        c.add(SPnT(name, throws=2, controls=1, table={(0,): 1, (1,): 2}, rfc=rfc, rf1=a, rf2=b,
                   c1="BAND", il_db=0.5, iso_db=30.0, rl_db=20.0, t_switch=150e-9))
    band_pass(c, "F1", "F1_IN", "F1_OUT", 0.9e9, 220e-9, 1.0e-9)
    c.add(SParams("F2", filter2_file(), port1="F2_IN", port2="F2_OUT"))
    c.add(RFLoad("RX", inp="RX"))
    return c


def main():
    res = selector().run(4e-6, rf_points=201)
    env = res.rf
    leak = env.leakage(STATES, TONES, unknown_tol_db=0.5)
    print("Selector |S21| per band state (rows) and test tone (columns):")
    print(leak.table())
    bands = {name: Band(lo, hi, network=lambda f, t=STATES[name]: env.snapshot(
        t, f, unknown_tol_db=0.5), nf_db=3.0) for name, (lo, hi) in BANDS.items()}
    rows = ber_table(bands, rates=[2e6, 10e6, 25e6])
    print("\nQPSK at BER 1e-6 through the selected path, receiver noise figure 3 dB:")
    print(format_table(rows))
    return leak, rows


if __name__ == "__main__":
    main()
