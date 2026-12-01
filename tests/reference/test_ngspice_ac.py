"""AC small-signal analysis vs ngspice .ac (M6 stage A, check A4)."""

import numpy as np
import pytest

from quirket.io import ngspice


@pytest.mark.reference
def test_ac_matches_ngspice():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "m6_checks", Path(__file__).resolve().parents[2] / "validation" / "m6_checks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    f = np.linspace(1e6, 3e9, 61)
    c = mod.a4_circuit()
    r = c.ac(f, {"IN": 1.0})
    net = c.spice().replace(
        ".end", "Iac 0 IN DC 0 AC 1\n.options temp=26.85 tnom=26.85\n.ac lin 61 1e6 3e9\n.end")
    _, d = ngspice.run_ac(net)
    for n in ("D1", "IN", "M", "X", "OUT"):
        ref = d[n.lower()]
        assert np.abs(r.v(n) - ref).max() <= 1e-4 * np.abs(ref).max()
