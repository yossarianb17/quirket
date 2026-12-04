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
import warnings
from pathlib import Path

import numpy as np

from quirket.core.waveform import DigitalTrace, Waveform

FORMAT = "quirket-result-1"
_LEVELS = ["0", "1", "Z", "X", "L", "H"]


def _block_nets(circuit) -> dict[str, dict[str, str]]:
    """Block name -> {pin: net} for every connected pin (what the viewer groups nets by)."""
    return {name: dict(sorted(blk._nets.items())) for name, blk in circuit.blocks.items()}


def _block_series(result) -> dict:
    """Signals the blocks themselves report after a run: ``Block.extra_signals()``."""
    out = {}
    for name, blk in getattr(result.circuit, "blocks", {}).items():
        try:
            out.update({f"{name} {k}": v for k, v in blk.extra_signals(float(result.stop)).items()})
        except Exception as e:  # noqa: BLE001  (extra rows only; never lose a run over them)
            warnings.warn(f"{name}: its extra signals were not saved ({type(e).__name__}: {e})", stacklevel=2)
    return out


def save(result, path, meta: dict | None = None, rf_freqs=None, series=None) -> Path:
    """Write a run to ``path`` (.qres). With an RF envelope, one S-parameter snapshot per RF
    state is stored on ``rf_freqs`` (default: around the carriers, see
    ``Envelope.default_freqs``; keep it inside the frequency range of any S-parameter data).

    ``series``: extra signals computed after the run, each on its own time base, as
    ``{name: (t, y, unit)}`` (for example per-symbol EVM of a link through the board); the
    viewer lists them as ``bb:name``. Blocks add their own (``Block.extra_signals``)."""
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
    txns = getattr(result.kernel, "transactions", None)
    if txns:
        info["transactions"] = {net: [x.summary() for x in lst]
                                for net, lst in sorted(txns.items()) if lst}
    hier = getattr(result.circuit, "hierarchy", None)
    if hier:
        info["hierarchy"] = hier
    rf = getattr(result, "rf", None)
    if rf is not None and rf.fc is not None:
        info["rf"] = _save_rf(rf, arrays, rf_freqs)
    env = getattr(result, "carrier", None)
    if env is not None:
        info["carrier"] = _save_carrier(env, result._col, arrays)
    series = {**_block_series(result), **(series or {})}
    if series:
        info["series"] = []
        for k, (name, (st, sy, unit)) in enumerate(series.items()):
            st, sy = np.asarray(st, dtype=float), np.asarray(sy, dtype=float)
            if st.shape != sy.shape or st.ndim != 1:
                raise ValueError(f"series {name!r}: t and y must be 1-D and the same length")
            arrays[f"series_t{k}"], arrays[f"series_y{k}"] = st, sy
            info["series"].append({"name": str(name), "unit": str(unit)})
    arrays["info"] = np.frombuffer(json.dumps(info).encode(), dtype=np.uint8)
    with open(path, "wb") as f:
        np.savez_compressed(f, **arrays)
    return path


CARRIER_MIN_HIGHER = 1e-3  # V peak: harmonics above the first are kept where they reach this


def _save_carrier(env, col: dict, arrays, chunk: int = 64) -> dict:
    """The carrier harmonics of a circuit-envelope run (``Result.carrier``, an HBResult), as
    complex peak phasors (float32 parts) on the envelope's own time steps: harmonic 1 of every
    recorded node, and harmonics 2 to K of a node where they reach ``CARRIER_MIN_HIGHER`` at
    some time (a run's every harmonic of every node would be K times the analog data, mostly
    numerical noise). Done a few nodes at a time, so a long run's samples are not copied whole."""
    hb, X = env.hb, env.samples  # (steps, N, unknowns)
    nodes = [(name, i) for name, i in sorted(col.items(), key=lambda kv: kv[1])
             if not name.startswith("#") and i < X.shape[2]]
    keep, parts = [], []
    for a in range(0, len(nodes), chunk):
        part = nodes[a: a + chunk]
        idx = [i for _, i in part]
        h = np.fft.fft(X[:, :, idx], axis=1)[:, 1: hb.K + 1, :] * (2.0 / hb.N)  # (steps, K, m)
        amp = np.abs(h).max(axis=0)  # (K, m)
        for j, (name, _) in enumerate(part):
            for k in range(1, hb.K + 1):
                if k == 1 or amp[k - 1, j] >= CARRIER_MIN_HIGHER:
                    keep.append([name, k])
                    parts.append(h[:, k - 1, j].astype(np.complex64))
    arrays["carrier_t"] = np.asarray(env.times, dtype=float)
    arrays["carrier_x"] = (np.stack(parts, axis=1) if parts
                           else np.zeros((len(env.times), 0), dtype=np.complex64))
    return {"f0": float(hb.f0), "harmonics": int(hb.K), "cols": keep,
            "min_higher": CARRIER_MIN_HIGHER}


def _save_rf(rf, arrays, freqs=None) -> dict:
    """Envelopes plus one S-parameter snapshot per distinct RF state (what the viewer needs)."""
    nets = sorted(rf.index, key=rf.index.get)
    state, first = rf.states()
    freqs = rf.default_freqs() if freqs is None else np.asarray(freqs, dtype=float)
    snaps = [rf.snapshot(t, freqs) for t in first]
    rf.set_state(float(rf.t[-1]))
    arrays["rf_t"] = np.asarray(rf.t, dtype=float)
    arrays["rf_x"] = np.asarray(rf.xc, dtype=complex)  # (carrier, time, net)
    arrays["rf_state"] = state
    arrays["rf_f"] = freqs
    arrays["rf_s"] = np.stack([n.s for n in snaps]) if snaps else np.zeros((0, freqs.size, 0, 0))
    ports = [e.block for e in rf.ports]
    return {"nets": nets, "fc": rf.fc, "carriers": list(rf.carriers), "ports": ports, "z0": [e.z0 for e in rf.ports],
            "sources": [e.block for e in rf.sources]}


class SavedRF:
    """The envelope part of a saved run: ``dbm(net)``, ``phasor(net)``, ``snapshot(t)``."""

    def __init__(self, z, info):
        self.info = info
        self.fc, self.ports, self.z0 = info["fc"], info["ports"], info["z0"]
        self.carriers = info.get("carriers", [self.fc])
        self.nets = info["nets"]
        self.t, x = z["rf_t"], z["rf_x"]
        self.xc = x[None] if x.ndim == 2 else x
        self.state, self.f, self.s = z["rf_state"], z["rf_f"], z["rf_s"]
        self._col = {n: i for i, n in enumerate(self.nets)}

    def _carrier(self, f):
        if f is None:
            if len(self.carriers) > 1:
                raise ValueError(f"carriers {self.carriers} Hz: pass f= to pick one")
            return 0
        k = int(np.argmin(np.abs(np.asarray(self.carriers) - float(f))))
        if abs(self.carriers[k] - float(f)) > 1e-9 * max(abs(float(f)), 1.0):
            raise KeyError(f"no carrier at {f:g} Hz (carriers {self.carriers})")
        return k

    def rows(self):
        """(row name, net, carrier) for every RF net and carrier: ``rf:NET``, or with several
        carriers ``rf:NET@1.485GHz``."""
        out = []
        for n in self.nets:
            for f in self.carriers:
                tag = "" if len(self.carriers) == 1 else f"@{f / 1e9:.6g}GHz"
                out.append((f"rf:{n}{tag}", n, f))
        return out

    def phasor(self, net, f=None):
        return self.xc[self._carrier(f), :, self._col[net]]

    def dbm(self, net, z=50.0, f=None) -> Waveform:
        p = np.abs(self.phasor(net, f)) ** 2 / (2.0 * z)
        return Waveform(self.t, 10.0 * np.log10(np.maximum(p, 1e-30) / 1e-3), f"P({net})")

    def state_at(self, t) -> int:
        k = int(np.clip(np.searchsorted(self.t, t, "right") - 1, 0, self.t.size - 1))
        return int(self.state[k])

    def snapshot(self, t):
        from quirket.rf.network import Network

        return Network(self.f, self.s[self.state_at(t)], self.z0, name=f"@ {t:g} s")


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
        self.rf = SavedRF(z, self.info["rf"]) if "rf" in self.info else None
        self.series = {e["name"]: (Waveform(z[f"series_t{k}"], z[f"series_y{k}"], e["name"]),
                                   e["unit"])
                       for k, e in enumerate(self.info.get("series", []))}
        car = self.info.get("carrier")
        self.f0 = car["f0"] if car else None
        if car:
            self._carrier_t, self._carrier_x = z["carrier_t"], z["carrier_x"]
            self._carrier_col = {(n, int(k)): j for j, (n, k) in enumerate(car["cols"])}

    def carrier_phasor(self, net: str, k: int = 1) -> np.ndarray:
        """Harmonic ``k`` of the carrier on a net at each envelope step (complex peak phasor,
        v = Re{V_k exp(j k w0 t)}), from a run made as a circuit envelope."""
        if self.f0 is None:
            raise ValueError("this run was not made as a circuit envelope: no carrier saved")
        j = self._carrier_col.get((net, int(k)))
        if j is None:
            raise KeyError(f"harmonic {k} of {net!r} was not saved (harmonic 1 of every node is; "
                           f"higher ones where they reach {self.info['carrier']['min_higher']:g} V)")
        return self._carrier_x[:, j].astype(complex)

    def carrier(self, net: str, k: int = 1) -> Waveform:
        """Peak amplitude of harmonic ``k`` of the carrier on a net over the envelope's steps
        (as ``Board.carrier`` in a test)."""
        return Waveform(self._carrier_t, np.abs(self.carrier_phasor(net, k)), f"{net} h{k}")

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

    def transactions(self, net: str) -> list[dict]:
        """The transfers delivered on a ``Bus`` net, as saved (``Transaction.summary()``:
        kind, data with bytes as ``{"hex": ...}``, meta, sender, t_start, t_end)."""
        return list(self.info.get("transactions", {}).get(net, []))

    def is_digital(self, net: str) -> bool:
        return net in self._digital and net not in self._col


def load(path) -> SavedResult:
    return SavedResult(path)
