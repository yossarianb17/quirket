"""Saved simulation results: one ``.qres`` file per run (a NumPy ``.npz`` archive).

``save(result, path, meta)`` writes the time axis, every recorded analog column (node voltages
and source currents), every digital net's level changes and a JSON metadata block (board,
blocks, which nets each block touches, run settings). ``load(path)`` gives back a
:class:`SavedResult` with the same ``v()``, ``i()`` and ``d()`` accessors as a live result, so
the viewer (M4) and scripts read a run without re-simulating it.

Net names are stored exactly as the circuit names them, which for an imported board are KiCad's
net names with the leading ``/`` dropped (``quirket.io.kicad.net_name``).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from quirket.core.waveform import DigitalTrace, Waveform

FORMAT = "quirket-result-1"
_LEVELS = ["0", "1", "Z", "X", "L", "H"]


def _block_nets(circuit) -> dict[str, dict[str, str]]:
    """Block name -> {pin: net} for every connected pin (what the viewer groups nets by)."""
    return {name: dict(sorted(blk._nets.items())) for name, blk in circuit.blocks.items()}


def save(result, path, meta: dict | None = None) -> Path:
    path = Path(path)
    cols = sorted(result._col, key=result._col.get)
    arrays = {"t": np.asarray(result.t, dtype=float),
              "analog": np.asarray(result._rec, dtype=float)}
    dig_names, dig_t, dig_v, dig_off = [], [], [], [0]
    for net, ev in sorted(result.kernel.history.items()):
        dig_names.append(net)
        dig_t.extend(t for t, _ in ev)
        dig_v.extend(_LEVELS.index(str(v)) if str(v) in _LEVELS else 3 for _, v in ev)
        dig_off.append(len(dig_t))
    arrays["digital_t"] = np.asarray(dig_t, dtype=float)
    arrays["digital_v"] = np.asarray(dig_v, dtype=np.int8)
    arrays["digital_offsets"] = np.asarray(dig_off, dtype=np.int64)
    try:
        blocks = _block_nets(result.circuit)
    except Exception:  # noqa: BLE001  (metadata only; never lose a run over it)
        blocks = {}
    info = {"format": FORMAT, "analog": cols, "digital": dig_names,
            "circuit": getattr(result.circuit, "name", ""), "stop": result.stop,
            "stats": {k: (float(v) if isinstance(v, (int, float)) else str(v))
                      for k, v in result.stats.items()},
            "blocks": blocks, "meta": meta or {}}
    arrays["info"] = np.frombuffer(json.dumps(info).encode(), dtype=np.uint8)
    with open(path, "wb") as f:
        np.savez_compressed(f, **arrays)
    return path


class SavedResult:
    """A run read back from disk: ``v(net)``, ``i(source)``, ``d(net)``, ``nets()``."""

    def __init__(self, path):
        z = np.load(Path(path))
        self.info = json.loads(bytes(z["info"]).decode())
        if self.info.get("format") != FORMAT:
            raise ValueError(f"{path}: not a {FORMAT} file")
        self.t = z["t"]
        self._analog = z["analog"]
        self._col = {n: i for i, n in enumerate(self.info["analog"])}
        off = z["digital_offsets"]
        dt, dv = z["digital_t"], z["digital_v"]
        self._digital = {n: [(float(dt[k]), _LEVELS[dv[k]] if _LEVELS[dv[k]] not in "01"
                              else int(_LEVELS[dv[k]])) for k in range(off[i], off[i + 1])]
                         for i, n in enumerate(self.info["digital"])}
        self.meta = self.info.get("meta", {})
        self.blocks = self.info.get("blocks", {})
        self.stop = self.info.get("stop")

    def nets(self) -> list[str]:
        """Analog node voltages (no source currents), then digital nets."""
        return [n for n in self.info["analog"] if not n.startswith("#")] + list(self._digital)

    def v(self, net: str) -> Waveform:
        if net in ("GND", "0", "gnd"):
            return Waveform(self.t, np.zeros_like(self.t), net)
        if net not in self._col:
            raise KeyError(f"net {net!r} was not recorded")
        return Waveform(self.t, self._analog[:, self._col[net]], net)

    def i(self, source: str) -> Waveform:
        key = "#i:" + source
        if key not in self._col:
            raise KeyError(f"current of {source!r} was not recorded")
        return Waveform(self.t, self._analog[:, self._col[key]], f"i({source})")

    def d(self, net: str) -> DigitalTrace:
        return DigitalTrace(self._digital.get(net, []), net)

    def is_digital(self, net: str) -> bool:
        return net in self._digital and net not in self._col


def load(path) -> SavedResult:
    return SavedResult(path)
