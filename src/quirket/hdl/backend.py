"""The narrow interface between Quirket and an HDL simulator.

Quirket owns time. A simulator only holds the design's state and, when asked, takes new input
values and settles (``eval``): no simulator here has its own clock or event queue. Any
simulator that can do that (Verilator through a compiled C shim today; GHDL or Icarus through
VPI later) plugs in by implementing :class:`Simulator` and registering a builder in
:data:`BACKENDS`.

Values are Python ints of the port's width (bit ``k`` of the int is bit ``k`` of the port).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Port:
    """A top-level port of the design: ``direction`` is ``"in"``, ``"out"`` or ``"inout"``."""

    name: str
    width: int
    direction: str


class Simulator:
    """One running instance of a compiled design."""

    ports: dict[str, Port]

    def set(self, port: str, value: int) -> None:
        """Set an input (takes effect at the next :meth:`eval`)."""
        raise NotImplementedError

    def get(self, port: str) -> int:
        """An output's value after the last :meth:`eval` (inputs read back as set)."""
        raise NotImplementedError

    def eval(self) -> None:
        """Settle the design on its current inputs: clocked processes whose clock input changed
        since the last ``eval`` fire, combinational logic settles."""
        raise NotImplementedError

    def probe(self, name: str) -> Probe:
        """An internal signal by hierarchical name (``core.state``, relative to the top
        module), read after each ``eval``. KeyError when the design has no such signal."""
        raise NotImplementedError

    def close(self) -> None:
        """Run the design's final blocks and free it."""


class Probe:
    name: str
    width: int

    def read(self) -> int:
        raise NotImplementedError


class ToolMissing(RuntimeError):
    """The simulator's toolchain is not installed (the part falls back to its Python model)."""


BACKENDS: dict[str, object] = {}
"""``sim`` name -> ``build(model) -> compiled design`` with ``.ports`` and ``.instance()``."""


def backend(sim: str):
    if sim not in BACKENDS:
        if sim == "verilator":
            from quirket.hdl import verilator  # noqa: F401  (registers itself)
        if sim not in BACKENDS:
            raise ValueError(f"no HDL simulator {sim!r} (have: {', '.join(sorted(BACKENDS)) or 'none'};"
                             " 'verilator' is built in)")
    return BACKENDS[sim]
