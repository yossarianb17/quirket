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


def run_noise(netlist: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Run ``netlist`` (must contain a .noise line); frequencies and the noise spectra
    (``onoise_spectrum``, ``inoise_spectrum``, V/sqrt(Hz), and per-device entries)."""
    ng = _instance()
    ng.destroy()
    ng.load_circuit(netlist)
    ng.run()
    name = next((p for p in ng.plot_names if p.lower().startswith("noise")
                 and "frequency" in ng.plot(None, p)), None)
    if name is None:
        raise RuntimeError("ngspice gave no noise spectrum")
    plot = ng.plot(None, name)
    f = np.real(np.asarray(plot["frequency"]._data))
    return f, {k.lower(): np.real(np.asarray(v._data)) for k, v in plot.items()
               if k != "frequency"}


def sparams(circuit, nodes: list[str], f_start: float, f_stop: float, points: int = 201,
            z0: float = 50.0, sweep: str = "lin"):
    """S-parameters between ``nodes`` of ``circuit`` from ngspice ``.ac`` (a Network): the
    circuit's SPICE netlist, each port terminated in ``z0`` and driven in turn by a 1 V AC
    source behind ``z0``, so S_jj = 2 V_j - 1 and S_ij = 2 V_i. ``sweep``: lin, or dec
    (``points`` per decade)."""
    import re

    from quirket.core.elements import GROUND
    from quirket.rf.network import Network

    def nm(n):
        return "0" if n in GROUND else re.sub(r"[^A-Za-z0-9_]", "_", n)

    if sweep not in ("lin", "dec"):
        raise ValueError(f"sweep {sweep!r}: lin or dec")
    if not hasattr(circuit, "_elements"):
        circuit._elaborate()  # a circuit not yet run or swept
    from quirket.core.elements import RFPort

    at_ports = {frozenset({"GND" if n in GROUND else n, "GND"}) for n in nodes}
    replaced = [e for e in circuit._elements if isinstance(e, RFPort) and e.active
                and frozenset("GND" if n in GROUND else n for n in e.nodes) in at_ports]
    for e in replaced:  # the port replaces an RF source or load on its net, as in Quirket
        e.active = False
    try:
        base = circuit.spice()
        names = circuit.spice_names
    finally:
        for e in replaced:
            e.active = True
    s, freqs = None, None
    for j in range(len(nodes)):
        extra = []
        for k, n in enumerate(nodes):
            if k == j:
                extra += [f"VQPORT{k} QPORT{k} 0 DC 0 AC 1", f"RQPORT{k} QPORT{k} {names.get(n, nm(n))} {z0:.15g}"]
            else:
                extra.append(f"RQPORT{k} {names.get(n, nm(n))} 0 {z0:.15g}")
        extra.append(".options rshunt=1e12")  # a DC path for nodes between series capacitors
        extra.append(f".ac {sweep} {int(points)} {f_start:.15g} {f_stop:.15g}")
        f, d = run_ac(base.replace(".end", "\n".join(extra) + "\n.end"))
        if s is None:
            freqs, s = f, np.zeros((f.size, len(nodes), len(nodes)), complex)
        for i, n in enumerate(nodes):
            v = d[names.get(n, nm(n)).lower()]
            s[:, i, j] = 2 * v - 1 if i == j else 2 * v
    return Network(freqs, s, z0, name=f"{circuit.name} (ngspice)")
