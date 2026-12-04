"""PDN impedance (quirket.pdn) against the closed form of a regulator and decap bank, and
against ngspice AC. Decision: vault/Milestones/M8-mixed-signal/Decisions/PDN - impedance.md."""

import numpy as np
import pytest

from quirket import Circuit
from quirket.blocks import Capacitor, Inductor, Resistor, VSource
from quirket.pdn import impedance, target_impedance

CAPS = [(100e-6, 5e-3, 2e-9), (10e-6, 3e-3, 1e-9), (100e-9, 20e-3, 0.5e-9)]  # C, ESR, ESL


def _bank():
    c = Circuit("pdn")
    c.add(VSource("VRM", p="vrm", n="GND", dc=1.0))
    c.add(Resistor("RVRM", a="vrm", b="x", value=2e-3))
    c.add(Inductor("LVRM", a="x", b="rail", value=20e-9))
    for k, (cap, esr, esl) in enumerate(CAPS):
        c.add(Capacitor(f"C{k}", a="rail", b="GND", c=cap, esr=esr, esl=esl))
    return c


def _closed_form(f):
    w = 2j * np.pi * f
    y = 1 / (2e-3 + w * 20e-9)
    for cap, esr, esl in CAPS:
        y = y + 1 / (esr + w * esl + 1 / (w * cap))
    return 1 / y


def test_bank_impedance_matches_closed_form():
    f = np.logspace(2, 9, 701)
    r = impedance(_bank(), "rail", f)
    assert np.max(np.abs(r.z / _closed_form(f) - 1)) < 1e-6


def test_target_bands_and_peaks():
    f = np.logspace(2, 9, 701)
    zt = target_impedance(1.0, 0.03, 2.0)  # 15 mohm
    assert zt == pytest.approx(0.015)
    r = impedance(_bank(), "rail", f, target=zt)
    ref = np.abs(_closed_form(f))
    bands = r.bands_over()
    assert not r.passed
    for lo, hi, worst in bands:
        m = (f >= lo) & (f <= hi)
        assert np.all(ref[m] > zt) and worst == pytest.approx(ref[m].max())
    over = ref > zt
    assert sum(((f >= lo) & (f <= hi)).sum() for lo, hi, _ in bands) == over.sum()
    # anti-resonances: between each pair of series resonances
    peaks = r.peaks()
    assert len(peaks) >= 2
    for fp, zp in peaks:
        k = int(np.argmin(np.abs(f - fp)))
        assert ref[k] >= ref[k - 1] and ref[k] >= ref[k + 1]


@pytest.mark.reference
def test_bank_impedance_matches_ngspice():
    from quirket.io import ngspice

    c = _bank()
    net = c.spice().replace(".end", "IPDN 0 rail AC 1\n.ac dec 50 100 1e9\n.end")
    f, vec = ngspice.run_ac(net)
    r = impedance(_bank(), "rail", f)
    assert np.max(np.abs(r.z / vec["rail"] - 1)) < 1e-4
