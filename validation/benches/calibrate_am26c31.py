"""Calibrate the AM26C31 output ramp so the differential 10-90 % time into 100 ohm is 5 ns.

Datasheet: TI SLLS103P section 5.7, tr(OD)/tf(OD) = 5 ns typ. Also reports |VOD| into 100 ohm
(5.5: 3.1 V typ) and VOL/VOH at 20 mA, so the model note can quote generated numbers.
Usage: python validation/benches/calibrate_am26c31.py
Writes validation/runs/M1-RS422-channel/calibration/am26c31.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from scipy.optimize import brentq

from quirket import Circuit
from quirket.blocks import ISource, Resistor, VSource
from quirket.digital import Pattern
from quirket.parts.ti import AM26C31

TARGET_TR = 5e-9


def bench(t_ramp, load=100.0):
    c = Circuit("am26c31_tr")
    c.add(VSource("V1", p="VCC", n="GND", dc=5.0))
    c.add(Pattern("P", OUT="A", init=0, times=(100e-9, 300e-9), levels=(1, 0)))
    c.add(AM26C31("U1", A="A", Y="Y", Z="Z", VCC="VCC", GND="GND", t_ramp=t_ramp))
    c.add(Resistor("RL", "Y", "Z", load))
    r = c.run(500e-9, reltol=1e-5)
    vod = r.v("Y") - r.v("Z")
    hi, lo = vod.at(290e-9), vod.at(90e-9)
    t10 = vod.crossings(lo + 0.1 * (hi - lo), +1)[0]
    t90 = vod.crossings(lo + 0.9 * (hi - lo), +1)[0]
    return t90 - t10, hi, lo


def vo_at(level, i_load):
    c = Circuit("am26c31_vo")
    c.add(VSource("V1", p="VCC", n="GND", dc=5.0))
    c.add(Pattern("P", OUT="A", init=level))
    c.add(AM26C31("U1", A="A", Y="Y", Z="Z", VCC="VCC", GND="GND"))
    # load current out of Y (positive i_load = sourcing from Y)
    c.add(ISource("IL", p="Y", n="GND", dc=i_load))
    r = c.run(50e-9)
    return float(r.v("Y").at(40e-9))


def main():
    t_ramp = brentq(lambda tr: bench(tr)[0] - TARGET_TR, 1e-9, 20e-9, xtol=1e-12)
    tr, hi, _lo = bench(t_ramp)
    out = {
        "t_ramp_s": t_ramp,
        "tr_od_s": tr,
        "vod_100ohm_V": hi,
        "voh_at_20mA_V": vo_at(1, 20e-3),
        "vol_at_20mA_V": vo_at(0, -20e-3),
        "datasheet": "TI SLLS103P: tr(OD) 5 ns typ; |VOD| 3.1 V typ; VOH 3.4 V typ; VOL 0.2 V typ",
    }
    text = json.dumps(out, indent=2)
    print(text)
    dest = Path(__file__).resolve().parents[1] / "runs" / "M1-RS422-channel" / "calibration"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "am26c31.json").write_text(text + "\n")
    return out


if __name__ == "__main__":
    main()
