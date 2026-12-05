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
    ADC_CLK = {clock = 100e6, jitter = 1e-12}               # white edge jitter, s rms (or
                                                            # phase_noise = [[1e3, -120], ...])
    DATA = {bits = "1011 0010", rate = 1e6, high = 3.3}     # NRZ bits (or prbs = n)
    RXD = {uart = "48 65 6c", baud = 115200, high = 3.3}    # 8N1 bytes, hex (or prbs = n)
    SCL = {i2c = "38: 03 7F; 50: 00 10 / 4", sda = "SDA", rate = 100e3}  # an I2C controller
    SCK = {protocol = "spi", data = "9F 00 00; 03 00 10", rate = 10e6, mode = 0,
           pins = {MOSI = "MOSI", CS = "FLASH_CS"}}   # any registered protocol's transactor

    ANT = {rf = 2.4e9, dbm = -60}                           # an RF generator (dbm may be (t, dBm) points)
    RFIN = {sine = 7.1e6, dbm = -50}                        # the same as a waveform in the transient
    OUT = {load = 50}                                       # a matched load, in ohms
    AUDIO = {r = 10e3}                                      # a resistor to ground (any analog net)

    [bench.band_L.supply.V5]           # a [[supply]]'s voltage for this bench (by its name
    volts = 4.5                        # or net): volts, or pwl = [[t, V], ...] (a ramp)

    [bench.band_L.params.U5]           # part settings for this bench only
    gain_db = 12

    [bench.band_L.blocks]              # assembly options: [blocks] entries for this bench only
    R29 = { skip = "not fitted on this build" }
    R30 = "default"                    # drop the project's entry: the usual rules map R30

    [bench.band_L.run]                 # solver settings for this bench, over [run]'s
    max_step = 20e-6                   # an oscillator needs steps well under its period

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
that mixes, switches or samples the signal (a sampling mixer, an ADC). An ``i2c`` drive on the SCL net
is a bus controller with open-drain pins on SCL and the ``sda`` net, running the script's
transfers (:func:`quirket.digital.i2c.parse_script`) from ``delay``; the board's pull-ups make
the high level, and its log is on the bench block (``BENCH_<net>``). A ``protocol`` drive is
the transactor of a registered protocol (:mod:`quirket.digital.protocols`: uart, spi, qspi,
rgmii, or the project's own) sending ``data`` (hex bytes, transactions split by ``;``) from
``delay``, ``gap`` apart; ``pins`` maps its roles to nets, and the drive's own net is its first
output role unless ``pins`` names that; every other key is a protocol setting.
A drive on a net an ideal voltage source already holds (a ``[[supply]]``) is an error: set a
supply's voltage with ``[bench.NAME.supply.SUPPLY]``, or from a test (``t.run(supply=...)``,
``--set supply.SUPPLY=V``, ``--sweep supply.SUPPLY=V1,V2``), which keeps its name and current.
Decision: vault/Milestones/M7-app/Decisions/App - RF board import.md (test benches);
vault/Milestones/M8-mixed-signal/Decisions/Parts - supply behaviour.md (supplies).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np

from quirket.digital.uart import prbs_bytes, uart_frame

WAVE_KEYS = ("dc", "pwl", "clock", "bits", "uart", "rf", "sine", "load", "r", "i2c", "protocol")
PROTOCOL_KEYS = {"protocol", "data", "pins", "delay", "gap"}
RF_OFF = -200.0  # dBm, drawn for a generator that is off


def _solver(name: str, run: dict) -> dict:
    """A bench's own solver settings (``[bench.NAME.run]``: ``max_step``, ``reltol``...)."""
    from quirket.system import SOLVER_KEYS

    extra = set(run) - set(SOLVER_KEYS)
    if extra:
        raise ValueError(f"bench {name!r}: [run] takes {', '.join(SOLVER_KEYS)}; "
                         f"not {', '.join(sorted(extra))}")
    return dict(run)


ENVELOPE_KEYS = ("f0", "harmonics", "step", "method")


def _envelope(name: str, env: dict) -> dict:
    """A bench run as a circuit envelope (``[bench.NAME.envelope]``: ``f0`` the carrier,
    default the bench's strongest ``sine`` drive (see :func:`strongest_sine`), ``harmonics``
    kept, ``step`` the slow step, ``method`` 'gear2' or 'be'). ``envelope = {}`` is not
    enough to ask for one: give at least one key (``harmonics = 7``, say)."""
    if not env:
        return {}
    extra = set(env) - set(ENVELOPE_KEYS)
    if extra:
        raise ValueError(f"bench {name!r}: [envelope] takes f0, harmonics, step, method; "
                         f"not {', '.join(sorted(extra))}")
    out = {"harmonics": int(env.get("harmonics", 7))}
    if "f0" in env:
        out["f0"] = float(env["f0"])
    if "step" in env:
        out["step"] = float(env["step"])
    if env.get("method", "gear2") not in ("gear2", "be"):
        raise ValueError(f"bench {name!r}: [envelope] method is 'gear2' or 'be'")
    out["method"] = env.get("method", "gear2")
    return out


def check_envelope_drives(drive: dict, f0: float, harmonics: int, step: float, where: str):
    """Refuse drives an envelope run would alias: a ``sine`` tone more than 1 / (20 step) from
    the nearest kept harmonic of ``f0`` (it rotates on the envelope at that offset, which the
    slow step must resolve), or above harmonic ``harmonics``; a clock, bit stream, UART or I2C
    faster than that (sampled at the slow steps)."""
    limit = 1.0 / (20.0 * step)
    for net, spec in drive.items():
        if not isinstance(spec, dict):
            continue
        if "sine" in spec:
            fs = spec["sine"] if isinstance(spec["sine"], list) else [spec["sine"]]
            for f in map(float, fs):
                k = round(f / f0)
                off = abs(f - k * f0)
                if k > harmonics:
                    raise ValueError(f"{where}: drive {net} at {f:g} Hz is harmonic {k} of the "
                                     f"envelope carrier {f0:g} Hz; only 0-{harmonics} are kept")
                if off > limit:
                    raise ValueError(
                        f"{where}: drive {net} at {f:g} Hz is {off:g} Hz from harmonic {k} of "
                        f"the envelope carrier {f0:g} Hz; a {step:g} s step resolves offsets up "
                        f"to {limit:g} Hz. Put f0 on a tone that relates them, shorten step, "
                        f"or run it as a transient")
        for key in ("clock", "rate", "baud"):
            if key in spec and float(spec[key]) > limit:
                raise ValueError(f"{where}: drive {net} ({key} {float(spec[key]):g}) is faster "
                                 f"than a {step:g} s envelope step resolves ({limit:g} Hz)")
        if "i2c" in spec and float(spec.get("rate", 100e3)) > limit:
            raise ValueError(f"{where}: drive {net} (I2C) is faster than a {step:g} s envelope "
                             f"step resolves ({limit:g} Hz)")


def strongest_sine(drive: dict) -> float | None:
    """The frequency of the strongest ``sine`` drive (its highest dBm at any time): the
    envelope's default carrier. A tone that drives a part hard (a mixer's LO) then stands still
    from step to step, and the weak ones rotate on the envelope (quirket.core.hb)."""
    best, f_best = -math.inf, None
    for spec in drive.values():
        if not (isinstance(spec, dict) and "sine" in spec):
            continue
        d = spec.get("dbm", -math.inf)
        level = max(float(p) for _t, p in d) if isinstance(d, list) else float(d)
        f = spec["sine"]
        f = float(f[0] if isinstance(f, list) else f)
        if level > best:
            best, f_best = level, f
    return f_best


BENCH_KEYS = {"drive", "params", "fixture", "stimulus", "settle", "stop", "doc", "test",
              "blocks", "run", "envelope", "supply"}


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
    run: dict = field(default_factory=dict)  # [bench.NAME.run]: solver settings over [run]'s
    envelope: dict = field(default_factory=dict)  # [bench.NAME.envelope]: run as an envelope
    supply: dict = field(default_factory=dict)  # [bench.NAME.supply.S]: a [[supply]]'s voltage

    @classmethod
    def from_config(cls, name: str, cfg: dict) -> Bench:
        extra = set(cfg) - BENCH_KEYS
        if extra:
            raise ValueError(f"bench {name!r}: unknown keys {sorted(extra)}; "
                             f"known: {sorted(BENCH_KEYS)}")
        for net, spec in cfg.get("drive", {}).items():
            waveform(spec, 1e-6, where=f"bench {name!r}, drive {net}")  # fail on load, not run
        supply = dict(cfg.get("supply", {}))
        for key, spec in supply.items():
            supply_points(spec, f"bench {name!r}, supply {key}")
        tests = cfg.get("test", [])
        if not isinstance(tests, list) or not all(isinstance(t, dict) and isinstance(t.get("type"), str)
                                                  for t in tests):
            raise ValueError(f"bench {name!r}: each [[bench.{name}.test]] needs type = \"...\"")
        stop = cfg.get("stop")
        return cls(name, dict(cfg.get("drive", {})), dict(cfg.get("params", {})),
                   list(cfg.get("fixture", [])), dict(cfg.get("stimulus", {})),
                   float(cfg.get("settle", 20e-6)), None if stop in (None, "auto") else float(stop),
                   str(cfg.get("doc", "")), [dict(t) for t in tests],
                   dict(cfg.get("blocks", {})), _solver(name, cfg.get("run", {})),
                   _envelope(name, cfg.get("envelope", {})), supply)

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
        if kind == "i2c":  # a bus: its transfers, not a voltage (the pull-ups set the levels)
            row.pop("pts", None)
            row["bus"] = [[a, b, lab] for a, b, lab in i2c_transfers(spec, net) if lab]
        if kind == "protocol":
            row.pop("pts", None)
            row["bus"] = [[a, b, lab] for a, b, lab in protocol_transfers(spec, net) if lab]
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


def supply_points(spec, where: str = "supply") -> list[tuple[float, float]]:
    """(t, V) points of a supply setting: volts, ``{volts = V}`` or ``{pwl = [[t, V], ...]}``."""
    if isinstance(spec, dict) and set(spec) == {"volts"}:
        spec = spec["volts"]
    if isinstance(spec, bool) or not (isinstance(spec, (int, float, str))
                                      or (isinstance(spec, dict) and set(spec) == {"pwl"})):
        raise ValueError(f"{where}: give volts, {{volts = V}} or {{pwl = [[t, V], ...]}}")
    if isinstance(spec, str):
        spec = _f(spec, where)
    return waveform(spec, 0.0, where)


def apply_supplies(supplies: list[dict], settings: dict, where: str) -> list[dict]:
    """``[[supply]]`` entries with ``settings`` ({supply name or net: setting}) applied: each
    gets ``pts``, its (t, V) points. A setting that names no supply is an error."""
    out, used = [], set()
    for s in supplies:
        hit = next((k for k in (s["name"], s["net"]) if k in settings), None)
        if hit is None:
            pts = [(0.0, float(s["volts"]))]
        else:
            pts = supply_points(settings[hit], f"{where}, supply {hit}")
            used.add(hit)
        out.append({**s, "pts": pts})
    extra = set(settings) - used
    if extra:
        names = sorted(f"{s['name']} ({s['net']})" for s in supplies) or ["none"]
        raise ValueError(f"{where}: no [[supply]] {', '.join(sorted(extra))}; supplies: "
                         f"{', '.join(names)}")
    return out


def held_by(circuit, net: str):
    """The ideal voltage source to ground that holds ``net``, if any (a supply)."""
    from quirket.blocks import VSource
    from quirket.core.elements import GROUND

    for blk in circuit.blocks.values():
        if isinstance(blk, VSource) and blk._nets.get("p") == net and \
                blk._nets.get("n", "GND") in GROUND:
            return blk
    return None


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
    if kind == "i2c":
        return _i2c_span(spec, where)
    if kind == "protocol":
        return [(0.0, 1.0), (protocol_transfers(spec, where)[-1][1], 1.0)]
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
        tie_r, tie_f = _clock_jitter(spec, f, n, where)
        if n and max(np.max(np.abs(tie_r)), np.max(np.abs(tie_f))) * 2 + rise >= min(duty, 1 - duty) * per:
            raise ValueError(f"{where}: the jitter moves edges past each other; it must stay "
                             "well under half the shorter of the high and low times")
        pts = [(0.0, low)]
        for k in range(n):
            t0 = delay + k * per
            t1 = t0 + tie_r[k]
            t2 = t0 + duty * per + tie_f[k]
            pts += [(max(t1, 0.0), low), (max(t1, 0.0) + rise, high), (t2, high), (t2 + rise, low)]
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


def _clock_jitter(spec, f, n, where):
    """Time interval error of a clock's rising and falling edges: ``jitter`` (s rms, white)
    and ``phase_noise`` ((offset Hz, dBc/Hz) points), drawn with ``seed``
    (:func:`quirket.phasenoise.tie`)."""
    jit = _f(spec.get("jitter", 0.0), f"{where} jitter")
    pn = spec.get("phase_noise")
    if jit < 0:
        raise ValueError(f"{where}: jitter is an rms time, 0 or more")
    if not jit and pn is None:
        return np.zeros(n), np.zeros(n)
    from quirket.phasenoise import PhaseNoise, tie

    if pn is not None:
        try:
            pn = PhaseNoise([(_f(a, where), _f(b, where)) for a, b in pn])
        except (TypeError, ValueError) as e:
            raise ValueError(f"{where}: phase_noise is a list of [offset Hz, dBc/Hz] "
                             f"points ({e})") from None
    seed = int(_f(spec.get("seed", 1), f"{where} seed"))
    both = tie(2 * n, 2 * f, f, jit, pn, seed)
    return both[0::2], both[1::2]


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


def _i2c_span(spec, where) -> list[tuple[float, float]]:
    """An I2C drive as two points, idle (1) from 0 to the script's estimated end: the bus
    levels come from the board's pull-ups, so only the span is drawn."""
    return [(0.0, 1.0), (i2c_transfers(spec, where)[-1][1], 1.0)]


def protocol_setup(spec, where="protocol"):
    """A ``protocol`` drive checked: (protocol class, settings, transactions as bytes)."""
    from quirket.digital import protocols

    try:
        proto = protocols.get(str(spec["protocol"]))
    except KeyError as e:
        raise ValueError(f"{where}: {e.args[0]}") from None
    settings = {k: v for k, v in spec.items() if k not in PROTOCOL_KEYS}
    extra = set(settings) - set(proto.params)
    if extra:
        raise ValueError(f"{where}: {proto.name} takes {sorted(proto.params)} and "
                         f"{sorted(PROTOCOL_KEYS - {'protocol'})} (not {sorted(extra)})")
    pins = spec.get("pins", {})
    if not isinstance(pins, dict) or set(pins) - set(proto.roles()) - {"VCC", "GND"}:
        raise ValueError(f"{where}: pins maps {proto.name} roles {list(proto.roles())} (and "
                         f"VCC, GND: the logic supply where outputs meet analog parts) to nets")
    try:
        data = proto.parse(spec.get("data", ""))
    except ValueError as e:
        raise ValueError(f"{where}: {e}") from None
    if not data:
        raise ValueError(f"{where}: {proto.name} needs data = \"hex bytes; more bytes\"")
    full = {k: v[0] for k, v in proto.params.items()} | settings
    return proto, full, data


def protocol_transfers(spec, where="protocol") -> list[tuple[float, float, str]]:
    """A protocol drive's transactions as ``(start, end, label)``, times from the protocol's
    own estimate, ``delay`` and ``gap``."""
    from quirket.core.digital import Transaction

    proto, full, data = protocol_setup(spec, where)
    t = _f(spec.get("delay", 0.0), f"{where} delay")
    gap = _f(spec.get("gap", 0.0), f"{where} gap")
    out = []
    for d in data:
        dt = proto().duration(Transaction("", d), full)
        lab = d[:16].hex(" ").upper() + (" ..." if len(d) > 16 else "")
        out.append((t, t + dt, lab))
        t += dt + gap
    return out


def i2c_transfers(spec, where="i2c") -> list[tuple[float, float, str]]:
    """An I2C drive's transfers as ``(start, end, label)``, times estimated from the script,
    ``rate`` and ``delay`` (the bus can stretch them); the last entry ends where the script
    does (``("", ...)`` for a closing wait). Labels read ``38 W 01 00``, ``50 W 00 R 2``."""
    from quirket.digital.i2c import parse_script

    extra = set(spec) - {"i2c", "sda", "rate", "delay"}
    if extra:
        raise ValueError(f"{where}: i2c takes sda, rate and delay (not {sorted(extra)})")
    if not spec.get("sda"):
        raise ValueError(f"{where}: i2c needs sda = \"NET\" (this drive's net is SCL)")
    try:
        steps = parse_script(spec["i2c"])
    except ValueError as e:
        raise ValueError(f"{where}: {e}") from None
    rate = _f(spec.get("rate", 100e3), f"{where} rate")
    if rate <= 0:
        raise ValueError(f"{where}: rate must be > 0 Hz")
    t = _f(spec.get("delay", 10e-6), f"{where} delay")
    out = []
    for st in steps:
        if st[0] == "wait":
            t += st[1]
            continue
        if st[0] == "w":
            n, lab = len(st[2]) + 1, f"{st[1]:02X} W {st[2].hex(' ').upper()}".rstrip()
        elif st[0] == "r":
            n, lab = st[2] + 1, f"{st[1]:02X} R {st[2]}"
        else:
            n, lab = len(st[2]) + st[3] + 2, f"{st[1]:02X} W {st[2].hex(' ').upper()} R {st[3]}"
        dt = (9 * n + 3 + (1 if st[0] == "wr" else 0)) / rate
        out.append((t, t + dt, lab))
        t += dt
    if not out or out[-1][1] < t:
        out.append((t, t, ""))
    return out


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
        src = held_by(circuit, net)
        if src is not None:
            raise ValueError(f"{where}: {net} is held by the voltage source {src.name} (a "
                             "[[supply]]); a drive would fight it. Set the supply for this "
                             f"bench with [bench.{bench.name}.supply.{src.name}] volts = ... "
                             "(or pwl = ...)")
        name = "BENCH_" + re.sub(r"\W", "_", net0)
        if isinstance(spec, dict) and "i2c" in spec:
            from quirket.digital.i2c import I2CScript, parse_script

            extra = set(spec) - {"i2c", "sda", "rate", "delay"}
            if extra or "sda" not in spec:
                raise ValueError(f"{where}: i2c takes sda = NET, and rate, delay (not "
                                 f"{sorted(extra)})" if extra else f"{where}: i2c needs sda = "
                                 "\"NET\" (this drive's net is SCL)")
            sda0 = str(spec["sda"])
            sda = (pins[sda0] if sda0 in (pins or {}) and sda0 not in doms
                   else (copper or {}).get(sda0, sda0))
            if sda not in doms:
                raise ValueError(f"{where}: no net {sda!r} in the circuit")
            try:
                parse_script(spec["i2c"])
            except ValueError as e:
                raise ValueError(f"{where}: {e}") from None
            circuit.add(I2CScript(name, SCL=net, SDA=sda, script=spec["i2c"],
                                  rate=_f(spec.get("rate", 100e3), f"{where} rate"),
                                  start_at=_f(spec.get("delay", 10e-6), f"{where} delay")))
            added.append(name)
            continue
        if isinstance(spec, dict) and "protocol" in spec:
            from quirket.digital import protocols

            proto, full, data = protocol_setup(spec, where)
            roles = dict(spec.get("pins", {}))
            first = proto.outputs[0] if proto.outputs else proto.roles()[0]
            roles.setdefault(first, net0)
            nets = {}
            for role, n0 in roles.items():
                n0 = str(n0)
                n = (pins[n0] if n0 in (pins or {}) and n0 not in doms
                     else (copper or {}).get(n0, n0))
                if n not in doms:
                    raise ValueError(f"{where}: no net {n!r} in the circuit ({role})")
                nets[role] = n
            settings = {k: v for k, v in full.items() if k in spec}
            circuit.add(protocols.transactor(proto.name)(
                name, script=tuple(data), start_at=_f(spec.get("delay", 0.0), f"{where} delay"),
                gap=_f(spec.get("gap", 0.0), f"{where} gap"), **nets, **settings))
            added.append(name)
            continue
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
