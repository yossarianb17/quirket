"""IBIS (I/O Buffer Information Specification) reader.

Reads the parts of an ``.ibs`` file a pin-level buffer model needs: ``[Component]``,
``[Package]``, ``[Pin]`` and each ``[Model]`` with its ``Model_type``, ``C_comp``,
input thresholds, ``[Voltage Range]`` / reference keywords, the four I-V tables
(``[Pullup]``, ``[Pulldown]``, ``[GND Clamp]``, ``[POWER Clamp]``) and ``[Ramp]``. Every value
keeps its typ / min / max columns; ``NA`` is ``None`` and falls back to typ when a corner is
picked. Numbers take the IBIS scale suffixes (``T G M k m u n p f``: ``M`` is mega, ``m``
milli) and ignore trailing units (``2.5pF``, ``50ohm``). Keywords match regardless of case and
of ``_`` versus space, and ``[Comment Char]`` is honoured.

Not read (stated, not silently dropped: they are listed in ``IbisModel.ignored``):
``[Rising Waveform]`` / ``[Falling Waveform]`` (the switching coefficients come from
``[Ramp]``), ``[Model Selector]``, ``[Submodel]``, ``[Driver Schedule]``, ``[Series ...]``,
multi-lingual ``[External Model]`` and the IBIS-AMI keywords.

The buffer itself is :class:`quirket.parts.io_buffer.IBISBuffer`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

SCALE = {"T": 1e12, "G": 1e9, "M": 1e6, "k": 1e3, "K": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9,
         "p": 1e-12, "f": 1e-15}
_NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([TGMkKmunpf]?)")
CORNERS = ("typ", "min", "max")
TABLES = ("pullup", "pulldown", "gnd_clamp", "power_clamp")


def number(tok: str) -> float | None:
    """An IBIS number: ``1.2n`` = 1.2e-9, ``3.3V`` = 3.3, ``NA`` = None."""
    tok = tok.strip()
    if tok.upper() == "NA":
        return None
    m = _NUM.match(tok)
    if not m:
        raise ValueError(f"not an IBIS number: {tok!r}")
    return float(m.group(1)) * SCALE.get(m.group(2), 1.0)


def _key(text: str) -> str:
    return re.sub(r"[\s_]+", "_", text.strip().lower())


@dataclass
class Triple:
    """typ / min / max of one quantity (``None`` where the file says NA)."""

    typ: float | None
    min: float | None = None
    max: float | None = None

    def at(self, corner: str = "typ") -> float | None:
        v = getattr(self, corner)
        return self.typ if v is None else v

    @classmethod
    def parse(cls, toks: list[str]) -> Triple:
        vals = [number(t) for t in toks[:3]]
        vals += [None] * (3 - len(vals))
        return cls(*vals)


@dataclass
class Table:
    """An I-V table: voltage, and current at typ / min / max (A, into the pin)."""

    v: list[float] = field(default_factory=list)
    i: dict[str, list[float | None]] = field(
        default_factory=lambda: {c: [] for c in CORNERS})

    def at(self, corner: str = "typ") -> tuple[list[float], list[float]]:
        """(v, i) at a corner; rows where the corner is NA take typ, rows with neither drop."""
        vs, cs = [], []
        for k, v in enumerate(self.v):
            cur = self.i[corner][k]
            if cur is None:
                cur = self.i["typ"][k]
            if cur is not None:
                vs.append(v)
                cs.append(cur)
        order = sorted(range(len(vs)), key=vs.__getitem__)
        return [vs[k] for k in order], [cs[k] for k in order]


@dataclass
class Ramp:
    """``[Ramp]``: dV and dt of the 20 %-80 % rising and falling edges into ``r_load``."""

    dv_r: Triple
    dt_r: Triple
    dv_f: Triple
    dt_f: Triple
    r_load: float = 50.0


@dataclass
class IbisModel:
    name: str
    model_type: str = ""
    c_comp: Triple = field(default_factory=lambda: Triple(0.0))
    vinl: Triple | None = None
    vinh: Triple | None = None
    vmeas: float | None = None
    voltage_range: Triple | None = None
    pullup_ref: Triple | None = None
    pulldown_ref: Triple | None = None
    gnd_clamp_ref: Triple | None = None
    power_clamp_ref: Triple | None = None
    tables: dict[str, Table] = field(default_factory=dict)
    ramp: Ramp | None = None
    ignored: list[str] = field(default_factory=list)

    @property
    def kind(self) -> str:
        """What the buffer can do: "input", "output", "3-state" (output with enable), "io",
        "open_drain" (pulls low only, possibly with I/O), "open_source" (pulls high only)."""
        t = self.model_type.lower().replace("-", "_")
        if t.startswith(("input", "terminator")):
            return "input"
        if "open_drain" in t or "open_sink" in t:
            return "open_drain"
        if "open_source" in t:
            return "open_source"
        if t.startswith(("i/o", "io")):
            return "io"
        if t.startswith(("3_state", "3state")):
            return "3-state"
        return "output"

    def rails(self, corner: str = "typ") -> tuple[float, float]:
        """(pull-up reference, pull-down reference) voltages at a corner: the reference
        keywords where given, else ``[Voltage Range]`` and 0."""
        hi = self.pullup_ref or self.voltage_range
        lo = self.pulldown_ref
        return (hi.at(corner) if hi else 0.0) or 0.0, (lo.at(corner) if lo else 0.0) or 0.0


@dataclass
class IbisPin:
    pin: str
    signal: str
    model: str
    r_pin: float | None = None
    l_pin: float | None = None
    c_pin: float | None = None


@dataclass
class IbisFile:
    path: str = ""
    version: str = ""
    component: str = ""
    manufacturer: str = ""
    package: dict[str, Triple] = field(default_factory=dict)  # r_pkg, l_pkg, c_pkg
    pins: dict[str, IbisPin] = field(default_factory=dict)
    models: dict[str, IbisModel] = field(default_factory=dict)

    def model(self, name: str) -> IbisModel:
        for k, m in self.models.items():
            if k.lower() == name.lower():
                return m
        raise KeyError(f"{self.path or 'IBIS file'}: no [Model] {name!r}; "
                       f"has {sorted(self.models)}")

    def pin_parasitics(self, pin: str | None, corner: str = "typ") -> tuple[float, float, float]:
        """(R, L, C) of the package path to a pin: the pin's own ``[Pin]`` columns where given,
        else ``[Package]`` at the corner, else 0."""
        out = []
        p = self.pins.get(str(pin)) if pin is not None else None
        for key in ("r", "l", "c"):
            own = getattr(p, f"{key}_pin") if p else None
            if own is None:
                t = self.package.get(f"{key}_pkg")
                own = t.at(corner) if t else 0.0
            out.append(own or 0.0)
        return tuple(out)


_SECTION_IGNORED = {"rising_waveform", "falling_waveform", "model_selector", "submodel",
                    "driver_schedule", "series_current", "series_mosfet", "series_pin_mapping",
                    "external_model", "algorithmic_model", "add_submodel", "composite_current",
                    "isso_pu", "isso_pd", "on", "off", "r_series", "l_series", "c_series",
                    "lc_series", "rc_series", "rl_series", "test_data", "test_load"}
_TRIPLE_KEYS = {"voltage_range": "voltage_range", "pullup_reference": "pullup_ref",
                "pulldown_reference": "pulldown_ref", "gnd_clamp_reference": "gnd_clamp_ref",
                "power_clamp_reference": "power_clamp_ref"}


def parse(text: str, path: str = "") -> IbisFile:
    """Parse IBIS text (see the module notes for what is read)."""
    out = IbisFile(path=path)
    comment = "|"
    section = ""
    model: IbisModel | None = None
    table: Table | None = None
    ramp: dict = {}
    for raw in text.splitlines():
        line = raw.split(comment, 1)[0] if comment else raw
        line = line.strip()
        if not line:
            continue
        if line.startswith("["):
            end = line.find("]")
            kw = _key(line[1:end])
            arg = line[end + 1:].strip()
            table = None
            if kw == "comment_char":
                comment = arg[:1] if arg else comment
                continue
            if kw == "end":
                break
            if kw == "model":
                if model is not None and ramp:
                    model.ramp = _ramp(ramp)
                ramp = {}
                model = IbisModel(name=arg.split()[0])
                out.models[model.name] = model
                section = "model"
                continue
            if kw in ("ibis_ver", "ibis_version"):
                out.version = arg
            elif kw == "component":
                out.component = arg
            elif kw == "manufacturer":
                out.manufacturer = arg
            elif kw in ("pullup", "pulldown", "gnd_clamp", "power_clamp") and model is not None:
                table = model.tables.setdefault(kw, Table())
            elif kw in _TRIPLE_KEYS and model is not None:
                setattr(model, _TRIPLE_KEYS[kw], Triple.parse(arg.split()))
            elif kw in _SECTION_IGNORED and model is not None and kw not in model.ignored:
                model.ignored.append(kw)
            section = kw
            continue
        toks = line.replace("=", " ").split()
        if table is not None:
            if len(toks) >= 2:
                table.v.append(number(toks[0]))
                vals = [number(t) for t in toks[1:4]]
                vals += [None] * (3 - len(vals))
                for c, v in zip(CORNERS, vals, strict=True):
                    table.i[c].append(v)
            continue
        if section == "package":
            k = _key(toks[0])
            if k in ("r_pkg", "l_pkg", "c_pkg"):
                out.package[k] = Triple.parse(toks[1:])
        elif section == "pin":
            if _key(toks[0]) == "signal_name" or toks[0].lower() == "pin":
                continue  # header row
            vals = [number(t) for t in toks[3:6]] + [None] * 3
            out.pins[toks[0]] = IbisPin(toks[0], toks[1], toks[2], *vals[:3])
        elif section == "model" and model is not None:
            k = _key(toks[0])
            if k == "model_type":
                model.model_type = toks[1]
            elif k == "c_comp":
                model.c_comp = Triple.parse(toks[1:])
            elif k in ("vinl", "vinh"):
                setattr(model, k, Triple(number(toks[1])))
            elif k == "vmeas":
                model.vmeas = number(toks[1])
        elif section == "ramp" and model is not None:
            k = _key(toks[0])
            if k in ("dv/dt_r", "dv/dt_f"):
                ramp[k] = toks[1:4]
            elif k == "r_load":
                ramp["r_load"] = number(toks[1])
        elif section == "temperature_range" and model is not None:
            pass
    if model is not None and ramp:
        model.ramp = _ramp(ramp)
    return out


def _ramp(d: dict) -> Ramp:
    def split(toks):
        dv, dt = [], []
        for t in (toks or []) + ["NA"] * (3 - len(toks or [])):
            if "/" in t:
                a, b = t.split("/", 1)
                dv.append(number(a))
                dt.append(number(b))
            else:
                dv.append(None)
                dt.append(None)
        return Triple(*dv), Triple(*dt)

    dv_r, dt_r = split(d.get("dv/dt_r"))
    dv_f, dt_f = split(d.get("dv/dt_f"))
    return Ramp(dv_r, dt_r, dv_f, dt_f, float(d.get("r_load") or 50.0))


_CACHE: dict[tuple[str, float], IbisFile] = {}


def load(path) -> IbisFile:
    """Read an ``.ibs`` file (cached by path and modification time)."""
    p = Path(path)
    key = (str(p.resolve()), p.stat().st_mtime)
    got = _CACHE.get(key)
    if got is None:
        got = _CACHE[key] = parse(p.read_text(errors="replace"), str(p))
    return got
