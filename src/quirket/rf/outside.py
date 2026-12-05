"""S-parameter data used outside its frequency range: one policy for a whole circuit.

Decision: vault/Milestones/M6-rf/Decisions/RF - data outside its range.md.

A vendor file often stops short of a sweep (a filter measured to 3 GHz on a board swept to
6 GHz). Each :class:`~quirket.rf.network.Network` has an ``outside`` policy: ``"error"`` stops the
analysis there, ``"hold"`` holds the edge point and records the span it was asked for. A
project sets the policy for every S-parameter data set of the circuit it builds (``[rf] outside``,
default ``"hold"``) and per part (``[blocks] FL1 = { ..., outside = "error" }``), the same way for
a KiCad board and a Python one: :func:`apply` walks the built circuit's blocks, whatever made
them. :func:`held` lists what was used outside its data, for a run's warnings; analyses that
give S-parameters flag the points that depend on held data (``Network.unknown``,
:data:`UNKNOWN_TOL_DB`).
"""

from __future__ import annotations

import numpy as np

from quirket.rf.network import OUTSIDE, Network

UNKNOWN_TOL_DB = 0.5
"""A result point depends on held data when replacing the held part's S there by an open, a
short, a match or a thru moves it by more than this (``quirket.rf.envelope._unknown``)."""

PROJECT_DEFAULT = "hold"
"""A project's policy when ``[rf] outside`` is not given."""


def _owned(blk) -> list[Network]:
    out = []
    for v in vars(blk).values():
        if isinstance(v, Network):
            out.append(v)
        elif isinstance(v, dict):
            out += [x for x in v.values() if isinstance(x, Network)]
    return out


def networks(circuit) -> list[tuple[str, Network]]:
    """(block name, network) for every S-parameter data set the circuit's blocks and elements
    hold, each network once."""
    seen, out = set(), []
    for blk in circuit.blocks.values():
        for n in _owned(blk):
            if id(n) not in seen:
                seen.add(id(n))
                out.append((blk.name, n))
    for e in getattr(circuit, "_elements", []):
        n = getattr(e, "net", None)
        if isinstance(n, Network) and id(n) not in seen:
            seen.add(id(n))
            out.append((getattr(e, "block", e.name), n))
    return out


def _check(how, where):
    if how not in OUTSIDE:
        raise ValueError(f"{where}: outside = {how!r}; give one of {', '.join(OUTSIDE)}")
    return how


def apply(circuit, default: str | None = None, parts: dict | None = None) -> None:
    """Set the ``outside`` policy of every network in ``circuit``: ``parts`` {ref: policy}
    for the blocks of a part (``U5``, ``U5.A``), else ``default`` on a network whose policy
    nobody set yet (a board's project set its own before a system of boards applies its
    default; None: leave it)."""
    parts = {str(k): _check(v, f"[blocks] {k}") for k, v in (parts or {}).items()}
    if default is not None:
        _check(default, "[rf]")
    for name, net in networks(circuit):
        ref = name.split(".", 1)[0].split("/")[-1]
        how = parts.get(name, parts.get(ref))
        if how is None and "outside" not in vars(net):
            how = default
        if how is not None:
            net.outside = how


def reset(circuit) -> None:
    """Forget the spans recorded so far (before a new analysis of the same circuit)."""
    for _name, net in networks(circuit):
        net.held_span = None


def held(circuit) -> list[dict]:
    """Every data set used outside its data so far: part, data range and the span asked for."""
    out = []
    for name, net in networks(circuit):
        if net.held_span is not None:
            out.append({"part": name, "data": [float(net.f[0]), float(net.f[-1])],
                        "used": [float(net.held_span[0]), float(net.held_span[1])]})
    return out


def holds_within(circuit, freqs) -> bool:
    """True when some network with the "hold" policy lacks data at one of ``freqs``."""
    f = np.atleast_1d(np.asarray(freqs, dtype=float))
    for _name, net in networks(circuit):
        if net.outside == "hold" and len(net.f) > 1 and (f.min() < net.f[0] or f.max() > net.f[-1]):
            return True
    return False


def _hz(x: float) -> str:
    for unit, k in (("GHz", 1e9), ("MHz", 1e6), ("kHz", 1e3)):
        if abs(x) >= k:
            return f"{x / k:.4g} {unit}"
    return f"{x:.4g} Hz"


def _span(lo: float, hi: float) -> str:
    return f"at {_hz(lo)}" if lo == hi else f"from {_hz(lo)} to {_hz(hi)}"


def flags(net: Network, ports) -> list[tuple[str, np.ndarray]]:
    """(entry, frequencies) for each entry of an analysed network that depends on held data
    (``net.unknown``): ``"S21 (A to B)"`` and where."""
    mask = getattr(net, "unknown", None)
    if mask is None or not np.any(mask):
        return []
    names = [p if isinstance(p, str) else f"{p[0]}-{p[1]}" for p in ports]
    return [(f"S{i + 1}{j + 1} ({names[j]} to {names[i]})", net.f[mask[:, i, j]])
            for i in range(mask.shape[1]) for j in range(mask.shape[2]) if mask[:, i, j].any()]


class Notes:
    """What a test's runs used outside S-parameter data, gathered over all its analyses and
    reported once: each part held (data range, span asked for) and each result entry flagged
    (the frequencies where it depends on held data)."""

    def __init__(self):
        self.parts: dict[str, dict] = {}
        self.entries: dict[str, set] = {}

    def add_held(self, circuit) -> None:
        for h in held(circuit):
            old = self.parts.get(h["part"])
            if old is not None:
                h["used"] = [min(old["used"][0], h["used"][0]), max(old["used"][1], h["used"][1])]
            self.parts[h["part"]] = h

    def add_flags(self, net: Network, ports, where: str = "") -> None:
        for entry, f in flags(net, ports):
            self.entries.setdefault(entry + where, set()).update(float(x) for x in f)

    def messages(self) -> list[str]:
        out = [f"{p}: S-parameters asked for {_span(*h['used'])}, outside its data "
               f"({_hz(h['data'][0])} to {_hz(h['data'][1])}); its edge values are held there"
               for p, h in sorted(self.parts.items())]
        for entry, fs in sorted(self.entries.items()):
            f = sorted(fs)
            out.append(f"{entry} depends on held S-parameter data by more than "
                       f"{UNKNOWN_TOL_DB:g} dB {_span(f[0], f[-1])} ({len(f)} frequenc{'y' if len(f) == 1 else 'ies'})")
        return out

    def to_dict(self) -> dict:
        return {"held": self.parts, "flagged": {k: sorted(v) for k, v in self.entries.items()}}


def messages(circuit) -> list[str]:
    """One warning per data set of ``circuit`` used outside its data (see :func:`held`)."""
    notes = Notes()
    notes.add_held(circuit)
    return notes.messages()
