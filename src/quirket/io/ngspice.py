"""Run a SPICE netlist in ngspice (shared library, via InSpice). Test reference only.

Decision: vault/Milestones/M0-setup/Decisions/Core - solver.md: ngspice is the reference oracle.
"""

from __future__ import annotations

import numpy as np

from quirket.core.waveform import Waveform

_NG = None


def available() -> bool:
    try:
        _instance()
        return True
    except Exception:  # noqa: BLE001 - any import/load failure means "not available"
        return False


def _instance():
    global _NG
    if _NG is None:
        from InSpice.Spice.NgSpice.Shared import NgSpiceShared

        _NG = NgSpiceShared.new_instance()
    return _NG


def version() -> str:
    ng = _instance()
    try:
        return f"ngspice-{ng.ngspice_version}"
    except Exception:  # noqa: BLE001
        return "ngspice (version unknown)"


def run(netlist: str) -> dict[str, Waveform]:
    """Run ``netlist`` (must contain a .tran line) and return node voltages and branch currents.

    Keys are lower-case SPICE vector names: ``"rxa"``, ``"v1#branch"``.
    """
    ng = _instance()
    ng.destroy()
    ng.load_circuit(netlist)
    ng.run()
    plot = ng.plot(None, ng.last_plot)
    t = np.real(np.asarray(plot["time"]._data))
    out = {}
    for name, vec in plot.items():
        if name == "time":
            continue
        out[name.lower()] = Waveform(t, np.real(np.asarray(vec._data)), name)
    return out


def run_ac(netlist: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Run ``netlist`` (must contain an .ac line); return frequencies and complex vectors."""
    ng = _instance()
    ng.destroy()
    ng.load_circuit(netlist)
    ng.run()
    plot = ng.plot(None, ng.last_plot)
    f = np.real(np.asarray(plot["frequency"]._data))
    out = {}
    for name, vec in plot.items():
        if name == "frequency":
            continue
        out[name.lower()] = np.asarray(vec._data, dtype=complex)
    return f, out
