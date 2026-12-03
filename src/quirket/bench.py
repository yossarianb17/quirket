"""Test benches: the stimulus and starting state a test runs the board in.

A bench is named in ``quirket.toml`` and any test picks it, the way a VHDL test bench wraps a
design: what drives which nets, part settings for the run, and how long the board settles
before a frequency-domain test reads its state. Nothing here knows a board. Example::

    [bench.band_L]
    settle = 20e-6                     # s; frequency-domain tests read the state after this
    stop = 1e-3                        # s; transient length for this bench (optional)

    [bench.band_L.drive]               # one entry per net
    BAND0 = 3.3                                            # DC volts
    BAND1 = {pwl = [[0, 0], [5e-6, 0], [5.1e-6, 3.3]]}     # (t, V) points
    CLK = {clock = 10e6, high = 3.3}                        # square wave
    DATA = {bits = "1011 0010", rate = 1e6, high = 3.3}     # NRZ bits (or prbs = n)
    RXD = {uart = "48 65 6c", baud = 115200, high = 3.3}    # 8N1 bytes, hex (or prbs = n)

    ANT = {rf = 2.4e9, dbm = -60}                           # an RF generator (dbm may be (t, dBm) points)
    RFIN = {sine = 7.1e6, dbm = -50}                        # the same as a waveform in the transient
    OUT = {load = 50}                                       # a matched load, in ohms
    AUDIO = {r = 10e3}                                      # a resistor to ground (any analog net)

    [bench.band_L.params.U5]           # part settings for this bench only
    gain_db = 12

    [bench.band_L.blocks]              # assembly options: [blocks] entries for this bench only
    R29 = { skip = "not fitted on this build" }
    R30 = "default"                    # drop the project's entry: the usual rules map R30

    [[bench.band_L.fixture]]           # fixtures and [stimulus] entries work as at top level
    ...

    [[bench.band_L.test]]              # the tests this bench is for (the app runs them on it)
    type = "sparams"
    ports = "J1, J2"
    at = [12e-6, 32e-6]                # marked times in the bench's run (frequency-domain tests)

A drive on a net whose pins are all digital becomes a :class:`~quirket.digital.Pattern` (level
1 above half the drive's high level); on any other net, an ideal voltage source to ground. An
``rf`` generator is solved as an envelope on the RF side; a ``sine`` generator (same settings:
``sine = Hz``, ``dbm``, ``z0``) is a waveform behind its ``z0`` in the transient, for a board
that mixes, switches or samples the signal (a sampling mixer, an ADC).
Decision: vault/Milestones/M7-app/Decisions/App - RF board import.md (test benches).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from itertools import pairwise

from quirket.digital.uart import prbs_bytes, uart_frame

WAVE_KEYS = ("dc", "pwl", "clock", "bits", "uart", "rf", "sine", "load", "r")
RF_OFF = -200.0  # dBm, drawn for a generator that is off
BENCH_KEYS = {"drive", "params", "fixture", "stimulus", "settle", "stop", "doc", "test",
              "blocks"}


@dataclass
class Bench:
    name: str
    drive: dict = field(default_factory=dict)
    params: dict = field(default_factory=dict)
    fixture: list = field(default_factory=list)
    stimulus: dict = field(default_factory=dict)
    settle: float = 20e-6
    stop: float | None = None
    doc: str = ""
    tests: list = field(default_factory=list)  # [[bench.NAME.test]]: {type, setting = value}
    blocks: dict = field(default_factory=dict)  # [bench.NAME.blocks]: [blocks] entries replaced

    @classmethod
    def from_config(cls, name: str, cfg: dict) -> Bench:
        extra = set(cfg) - BENCH_KEYS
        if extra:
            raise ValueError(f"bench {name!r}: unknown keys {sorted(extra)}; "
                             f"known: {sorted(BENCH_KEYS)}")
        for net, spec in cfg.get("drive", {}).items():
            waveform(spec, 1e-6, where=f"bench {name!r}, drive {net}")  # fail on load, not run
        tests = cfg.get("test", [])
        if not isinstance(tests, list) or not all(isinstance(t, dict) and isinstance(t.get("type"), str)
                                                  for t in tests):
            raise ValueError(f"bench {name!r}: each [[bench.{name}.test]] needs type = \"...\"")
        stop = cfg.get("stop")
        return cls(name, dict(cfg.get("drive", {})), dict(cfg.get("params", {})),
                   list(cfg.get("fixture", [])), dict(cfg.get("stimulus", {})),
                   float(cfg.get("settle", 20e-6)), None if stop in (None, "auto") else float(stop),
                   str(cfg.get("doc", "")), [dict(t) for t in tests],
                   dict(cfg.get("blocks", {})))

    def last_event(self) -> float:
        """Time of the last scheduled change across the drives (clocks count as none)."""
        t = 0.0
        for spec in self.drive.values():
            if not (isinstance(spec, dict) and "clock" in spec):
                pts = waveform(spec, 0.0)
                t = max(t, pts[-1][0] if pts else 0.0)
        return t


def lanes(drive: dict, stop: float, max_points: int = 4000) -> list[dict]:
    """What the app draws for each drive up to ``stop``: its (t, V) points, or for a drive too
    dense to draw point by point (a fast clock over a long run) its low and high levels and
    the time it starts toggling (``dense``). An entry with ``error`` says what is wrong."""
    out = []
    for net, spec in drive.items():
        kind = next((k for k in WAVE_KEYS if isinstance(spec, dict) and k in spec), "dc")
        try:
            pts = waveform(spec, stop, where=f"drive {net}")
        except ValueError as e:
            out.append({"net": net, "kind": kind, "error": str(e)})
            continue
        row = {"net": net, "kind": kind}
        if kind in ("rf", "sine", "load", "r"):
            row["unit"] = "ohm" if kind in ("load", "r") else "dBm"
        if len(pts) > max_points:
            vs = [v for _t, v in pts]
            row.update(dense=True, lo=min(vs), hi=max(vs), t0=pts[1][0] if len(pts) > 1 else 0.0)
        else:
            row["pts"] = [[t, v] for t, v in pts]
        if kind == "uart" and isinstance(spec, dict) and "uart" in spec:  # byte labels at each start bit
            try:
                data = _hex(spec["uart"], net)
                ui = 1.0 / float(spec["baud"])
                t = float(spec.get("delay", 0.0)) + (2 if "idle_bits" not in spec else int(spec["idle_bits"])) * ui
                row["labels"] = [[t + 10 * k * ui, f"0x{b:02x}"] for k, b in enumerate(data[:64])]
            except (ValueError, KeyError, TypeError):
                pass
        out.append(row)
    return out


def benches(config: dict) -> dict[str, Bench]:
    """The ``[bench.*]`` tables of a project, checked."""
    return {k: Bench.from_config(k, v) for k, v in config.get("bench", {}).items()}


def pick(config: dict, name: str | None) -> Bench | None:
    """The bench ``name`` (blank: ``[run] bench``, else none)."""
    name = (name or config.get("run", {}).get("bench") or "").strip()
    if not name:
        return None
    all_ = benches(config)
    if name not in all_:
        raise ValueError(f"no bench {name!r} in quirket.toml; benches: {sorted(all_) or 'none'}")
    return all_[name]


def _f(x, what):
    try:
        return float(x)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: {x!r} is not a number") from None


def _nrz(bits, rate, high, low, delay, rise):
    """NRZ points: the line holds the first bit's level until ``delay``."""
    ui = 1.0 / rate
    level = high if bits and bits[0] else low
    pts = [(0.0, level)]
    for k, b in enumerate(bits):
        v = high if b else low
        if v != level:
            t = delay + k * ui
            pts += [(t, level), (t + rise, v)]
            level = v
    return pts


def waveform(spec, stop: float, where: str = "drive") -> list[tuple[float, float]]:
    """(t, V) points of one drive up to ``stop`` (only clocks need it)."""
    if isinstance(spec, (int, float)):
        return [(0.0, float(spec))]
    if not isinstance(spec, dict):
        raise ValueError(f"{where}: give volts or a table with one of {list(WAVE_KEYS)}")  # noqa: TRY004 (shown to the user as a config error)
    kind = [k for k in WAVE_KEYS if k in spec]
    if len(kind) != 1:
        raise ValueError(f"{where}: give exactly one of {list(WAVE_KEYS)}")
    kind = kind[0]
    if kind in ("rf", "sine", "load"):
        return _rf_points(spec, kind, where)
    if kind == "r":
        if set(spec) != {"r"}:
            raise ValueError(f"{where}: r (a resistor to ground) has no setting "
                             f"{sorted(set(spec) - {'r'})}")
        ohms = _f(spec["r"], where)
        if not (ohms > 0 and math.isfinite(ohms)):
            raise ValueError(f"{where}: ohms must be more than 0")
        return [(0.0, ohms)]
    high = _f(spec.get("high", 3.3), f"{where} high")
    low = _f(spec.get("low", 0.0), f"{where} low")
    delay = _f(spec.get("delay", 0.0), f"{where} delay")
    rise = _f(spec.get("rise", 1e-9), f"{where} rise")
    if kind == "dc":
        return [(0.0, _f(spec["dc"], where))]
    if kind == "pwl":
        pts = [(_f(t, where), _f(v, where)) for t, v in spec["pwl"]]
        if not pts or any(b[0] < a[0] for a, b in pairwise(pts)):
            raise ValueError(f"{where}: pwl times must rise")
        return pts
    if kind == "clock":
        f = _f(spec["clock"], where)
        if f <= 0:
            raise ValueError(f"{where}: clock must be > 0 Hz")
        duty = _f(spec.get("duty", 0.5), f"{where} duty")
        per = 1.0 / f
        n = int(max(0.0, stop - delay) / per) + 1
        if n > 200_000:
            raise ValueError(f"{where}: {n} clock cycles to the stop time; give a shorter stop")
        pts = [(0.0, low)]
        for k in range(n):
            t0 = delay + k * per
            pts += [(t0, low), (t0 + rise, high), (t0 + duty * per, high),
                    (t0 + duty * per + rise, low)]
        return pts
    rate_key = "rate" if kind == "bits" else "baud"
    if rate_key not in spec:
        raise ValueError(f"{where}: {kind} needs {rate_key} = ...")
    rate = _f(spec[rate_key], f"{where} {rate_key}")
    if kind == "bits":
        if "prbs" in spec:
            bits = [(byte >> k) & 1 for byte in prbs_bytes(int(spec["prbs"])) for k in range(8)]
        else:
            s = re.sub(r"[\s_]", "", str(spec["bits"]))
            if not re.fullmatch(r"[01]+", s):
                raise ValueError(f"{where}: bits are 0s and 1s")
            bits = [int(c) for c in s]
        return _nrz(bits, rate, high, low, delay, rise)
    data = prbs_bytes(int(spec["prbs"])) if "prbs" in spec else _hex(spec["uart"], where)
    idle = 2 if "idle_bits" not in spec else int(spec["idle_bits"])
    bits = [1] * idle + [b for byte in data for b in uart_frame(byte)] + [1]
    return _nrz(bits, rate, high, low, delay, rise)


def _rf_points(spec, kind, where) -> list[tuple[float, float]]:
    """(t, dBm) points of an RF generator, or a load's ohms: checked, as lanes draw them."""
    extra = set(spec) - ({kind, "dbm", "z0"} if kind in ("rf", "sine") else {"load"})
    if extra:
        raise ValueError(f"{where}: {kind} has no setting {sorted(extra)}")
    z0 = _f(spec.get("z0", 50.0) if kind != "load" else spec["load"], where)
    if not (z0 > 0 and math.isfinite(z0)):
        raise ValueError(f"{where}: ohms must be more than 0")
    if kind == "load":
        return [(0.0, z0)]
    carriers = [_f(f, where) for f in (spec[kind] if isinstance(spec[kind], list) else [spec[kind]])]
    if not carriers or not all(f > 0 and math.isfinite(f) for f in carriers):
        raise ValueError(f"{where}: {kind} takes a carrier frequency in Hz, more than 0")
    if "dbm" not in spec:
        raise ValueError(f"{where}: {kind} needs dbm = ... (its power)")
    d = spec["dbm"]
    try:
        pts = [(_f(t, where), _f(p, where)) for t, p in d] if isinstance(d, list) else [(0.0, _f(d, where))]
    except TypeError:
        raise ValueError(f"{where}: dbm takes a number or [time, dBm] points") from None
    if not pts or any(b[0] < a[0] for a, b in pairwise(pts)):
        raise ValueError(f"{where}: dbm times must rise")
    if any(math.isnan(p) or p == math.inf or not math.isfinite(t) for t, p in pts):
        raise ValueError(f"{where}: dbm must be a number")
    return [(t, max(p, RF_OFF)) for t, p in pts]


def _hex(x, where) -> bytes:
    if isinstance(x, list):
        return bytes(int(v) for v in x)
    try:
        return bytes.fromhex(str(x))
    except ValueError:
        raise ValueError(f"{where}: uart takes hex bytes like \"48 65 6c\"") from None


def net_domains(circuit) -> dict[str, set[str]]:
    """{net: {domains of the pins on it}} before elaboration."""
    out: dict[str, set[str]] = {}
    for blk in circuit.blocks.values():
        for pname, pin in blk.pins().items():
            net = blk._nets.get(pname)
            if net is not None:
                out.setdefault(net, set()).add(pin.domain)
    return out


def apply_drives(circuit, bench: Bench, stop: float, copper=None, pins=None) -> list[str]:
    """Add the bench's drives to ``circuit``; the names of the blocks added. ``copper`` maps a
    net modelled as copper (its pins each on their own node) to the node a drive goes on: the
    net's home node, at its connector where it has one. ``pins`` maps a part's pin written
    ``REF.PIN`` (``J1.1``) to its node, so a drive can name a pin on an unnamed net."""
    from quirket.blocks import VSource
    from quirket.digital import Pattern

    doms = net_domains(circuit)
    added = []
    for net0, spec in bench.drive.items():
        where = f"bench {bench.name!r}, drive {net0}"
        if net0 in (pins or {}) and net0 not in doms:
            net, by_copper = pins[net0], pins[net0] not in doms  # a pin's own node is copper
        else:
            net = (copper or {}).get(net0, net0)
            by_copper = net != net0
        if by_copper or net in (copper or {}).values():
            doms.setdefault(net, set()).add("analog")  # copper: an analog node
        if net not in doms:
            raise ValueError(f"{where}: no net {net!r} in the circuit")
        name = "BENCH_" + re.sub(r"\W", "_", net0)
        if isinstance(spec, dict) and "r" in spec:
            from quirket.blocks import Resistor

            if doms[net] == {"digital"}:
                raise ValueError(f"{where}: {net} is a logic net; a resistor needs an analog net")
            circuit.add(Resistor(name, a=net, b="GND", r=waveform(spec, stop, where)[0][1]))
            added.append(name)
            continue
        if isinstance(spec, dict) and "sine" in spec:
            from quirket.blocks import SineSource

            if "rf" in doms[net]:
                raise ValueError(f"{where}: {net} is an RF net; give it rf = ... (a sine is "
                                 "for nets solved as waveforms)")
            pts = waveform(spec, stop, where)
            f = spec["sine"]
            circuit.add(SineSource(name, p=net, n="GND", f=f if isinstance(f, list) else float(f),
                                   z0=float(spec.get("z0", 50.0)),
                                   p_dbm=[(t, None if p <= RF_OFF else p) for t, p in pts]))
            added.append(name)
            continue
        if isinstance(spec, dict) and ("rf" in spec or "load" in spec):
            from quirket.rf.blocks import RFLoad, RFSource

            pts = waveform(spec, stop, where)
            if "rf" in spec:
                f = spec["rf"]
                circuit.add(RFSource(name, out=net, f=f if isinstance(f, list) else float(f), z0=float(spec.get("z0", 50.0)),
                                     p_dbm=[(t, None if p <= RF_OFF else p) for t, p in pts]))
            else:
                circuit.add(RFLoad(name, inp=net, z0=float(spec["load"])))
            added.append(name)
            continue
        if "rf" in doms[net]:
            raise ValueError(f"{where}: {net} is an RF net; give it rf = ... or load = ..., or drive a control or supply net")
        pts = waveform(spec, stop, where)
        if doms[net] == {"digital"}:
            hi = max(v for _t, v in pts) or 1.0
            lv = [int(v > 0.5 * hi) for _t, v in pts]
            times, levels = [], []
            for (t, _v), x in zip(pts[1:], lv[1:]):
                if x != (levels[-1] if levels else lv[0]):
                    times.append(t)
                    levels.append(x)
            circuit.add(Pattern(name, OUT=net, init=lv[0], times=tuple(times),
                                levels=tuple(levels)))
        elif len(pts) == 1:
            circuit.add(VSource(name, p=net, n="GND", dc=pts[0][1]))
        else:
            circuit.add(VSource(name, p=net, n="GND", pwl=pts))
        added.append(name)
    return added
