"""Synthetic RF front end on the shared timeline (M6 stage B1, circuit envelope).

Antenna -> SP2T -> one of two lumped band-pass filters (900 MHz, 1.8 GHz) -> SP2T -> LNA -> load.
A logic block powers the LNA up through a load switch at 1 us and moves both band switches from
the 900 MHz filter to the 1.8 GHz filter at 4 us; the carrier is 1.8 GHz. The transient runs the
logic, the load switch and the LNA supply; the envelope then gives the RF gain over time, and a
snapshot gives S21 over frequency at any time.

Every part here is synthetic (generic switch numbers, hand-picked filter values, a flat 15 dB
amplifier): no board design data.

Usage: python examples/rf_front_end_envelope.py [plot.png] [run.qres]
Then ``quirket view run.qres`` (or ``--html page.html``) shows the RF power traces next to the
logic and supply traces, with the S-parameter snapshot at the cursor.
"""

from __future__ import annotations

import sys

import numpy as np

from quirket import Analog, Block, Circuit, Digital
from quirket.blocks import Capacitor, Inductor, VSource
from quirket.rf import Network
from quirket.rf.blocks import RFAmp, RFLoad, RFSource, SPnT

FC = 1.8e9


class Sequencer(Block):
    """Power the LNA up at 1 us, change band at 4 us."""

    en = Digital(out=True)
    band = Digital(out=True)

    async def process(self):
        self.en.set(0)
        self.band.set(0)
        await self.delay(1e-6)
        self.en.set(1)
        await self.delay(3e-6)
        self.band.set(1)


class LoadSwitch(Block):
    """Logic-enabled supply switch (0.2 ohm on, 200 ns turn-on ramp)."""

    en = Digital()
    vin = Analog()
    vout = Analog()

    def build(self, b):
        self._out = b.driver(self.vout, self.vin, "GND", r_up=0.2, r_dn=1e3, t_rise=200e-9)

    @Block.on(en)
    def _enable(self, level, t):
        self._out.set(level)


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


def front_end():
    c = Circuit("front_end")
    c.add(Sequencer("MCU", en="LNA_EN", band="BAND"))
    c.add(VSource("V5", "5V", "GND", dc=5.0))
    c.add(LoadSwitch("U4", en="LNA_EN", vin="5V", vout="VDD_LNA"))
    c.add(Capacitor("C_LNA", "VDD_LNA", "GND", 100e-9))
    c.add(RFSource("ANT", out="ANT", f=FC, p_dbm=-40.0))
    for name, rfc, a, b in (("SW1", "ANT", "F1_IN", "F2_IN"), ("SW2", "LNA_IN", "F1_OUT",
                                                                 "F2_OUT")):
        c.add(SPnT(name, throws=2, controls=1, table={(0,): 1, (1,): 2}, rfc=rfc, rf1=a, rf2=b,
                   c1="BAND", il_db=0.4, iso_db=35.0, rl_db=20.0, t_switch=150e-9))
    band_pass(c, "F1", "F1_IN", "F1_OUT", 0.9e9, 47e-9, 6.8e-9)
    band_pass(c, "F2", "F2_IN", "F2_OUT", 1.8e9, 22e-9, 3.3e-9)
    f = np.array([0.1e9, 6e9])
    s = np.zeros((2, 2, 2), complex)
    s[:, 0, 0], s[:, 1, 1], s[:, 0, 1] = 0.1, 0.1, 0.01
    s[:, 1, 0] = 10 ** (15 / 20)
    c.add(RFAmp("LNA", Network(f, s, name="flat 15 dB"), inp="LNA_IN", out="RX", vdd="VDD_LNA",
                v_on=4.5, v_off=2.5, idd=20e-3, s21_off_db=-30.0))
    c.add(RFLoad("RX", inp="RX"))
    return c


def settle(w, t0, tol_db=0.5):
    """Time after t0 until the trace stays within tol_db of its final value."""
    m = w.t >= t0
    t, y = w.t[m], w.y[m]
    off = np.where(np.abs(y - y[-1]) > tol_db)[0]
    return 0.0 if off.size == 0 else t[min(off[-1] + 1, t.size - 1)] - t0


def main(plot=None, qres=None):
    c = front_end()
    res = c.run(6e-6, rf_points=601)
    g = res.rf.gain_db("RX", "ANT")
    print(f"RF states solved: {res.rf.n_states} for {res.rf.t.size} samples")
    for t in (0.5e-6, 3e-6, 5.5e-6):
        print(f"t = {t * 1e6:.1f} us: VDD_LNA {res.v('VDD_LNA').at(t):.2f} V, "
              f"gain {g.at(t):6.2f} dB, RX {res.rf.dbm('RX').at(t):6.1f} dBm")
    print(f"LNA power-up: gain within 0.5 dB of final {settle(g.window(0, 4e-6), 1e-6) * 1e9:.0f}"
          f" ns after enable")
    print(f"band change: gain within 0.5 dB of final {settle(g, 4e-6) * 1e9:.0f} ns after the "
          f"control edge (quasi-static: filter group delay not included)")
    f = np.linspace(0.5e9, 2.5e9, 401)
    snaps = {t: res.rf.snapshot(t, f) for t in (3e-6, 5.5e-6)}
    for t, n in snaps.items():
        print(f"snapshot at {t * 1e6:.1f} us: S21 at 0.9 / 1.8 GHz "
              f"{n.interp([0.9e9]).s_db(2, 1)[0]:.1f} / {n.interp([1.8e9]).s_db(2, 1)[0]:.1f} dB")
    if plot:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(1, 2, figsize=(12, 4.2))
        ax[0].plot(g.t * 1e6, g.y, label="RF gain ANT to RX (dB)")
        ax[0].set_xlabel("µs")
        ax[0].set_ylabel("dB")
        a2 = ax[0].twinx()
        a2.plot(res.t * 1e6, res.v("VDD_LNA").y, "C1", label="VDD_LNA (V)")
        a2.set_ylabel("V")
        ax[0].set_title("Envelope: LNA power-up at 1 µs, band change at 4 µs")
        for t, n in snaps.items():
            ax[1].plot(f / 1e9, n.s_db(2, 1), label=f"S21 at {t * 1e6:.1f} µs")
        ax[1].set_xlabel("GHz")
        ax[1].set_ylabel("dB")
        ax[1].set_title("Snapshots at two cursor times")
        ax[1].legend()
        fig.tight_layout()
        fig.savefig(plot, dpi=110)
        print(f"plot: {plot}")
    if qres:
        from quirket.results import save

        save(res, qres, {"view": {"nets": ["BAND", "LNA_EN", "VDD_LNA", "rf:LNA_IN", "rf:RX"],
                                  "a": 5e-6}})
        print(f"result: {qres}")
    return res


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None, sys.argv[2] if len(sys.argv) > 2 else None)
