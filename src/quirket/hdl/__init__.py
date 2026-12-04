"""HDL co-simulation: a part whose behaviour is its Verilog or SystemVerilog source.

An FPGA or CPLD keeps its part type on the board; its model points at the HDL::

    from quirket.hdl import hdl

    rx = hdl(top="rx_top", sources=["rtl/*.sv"], sim="verilator",
             io={"standard": "LVCMOS33", "drive": 8}, supplies=["VCCO"])
    U3 = rx.block("U3", clk="CLK50", rst_n="NRST", **{"led[0]": "LED0"})

or, in a project's ``quirket.toml``::

    [blocks.U3]
    hdl = { top = "rx_top", sources = ["rtl/*.sv"] }
    io = { standard = "LVCMOS33", drive = 8 }

The board, the bench and the viewer do not know the part is HDL. How it works:

* **Pins are ports.** Each top-level port becomes a digital pin (a vector port one pin per bit,
  ``name[k]``). On a KiCad board a port goes to the pin whose name matches it (``CLK`` for
  ``clk``, ``LED3`` or ``LED[3]`` for ``led[3]``, ``~{RST}`` for ``rst_n``); ``pins`` maps the
  rest (``{"led[0]": "45"}``, port or bit name to board pin number).
* **Quirket owns time.** The design is compiled once (Verilator, cached by a hash of its
  sources) and only settles when an input pin changes: it never runs its own clock or steps
  the analog solve. Outputs change ``t_co`` after the input change that caused them. A logic
  event that changes nothing analog costs the analog solve nothing (the digital lane, M8
  stage A); where an output meets analog parts its I/O standard (``io``) sets the drive and
  inputs are read against its thresholds (:mod:`quirket.hdl.io`).
* **Streams at the transaction level.** ``streams`` maps a ``Bus`` pin to a valid/ready/data
  (/last) handshake in the design, sampled on a clock's rising edge: a wide internal bus
  never becomes nets, and the design exchanges whole words or frames with the protocol
  models (:mod:`quirket.digital.protocols`) or any other ``Bus`` part.
* **Probes.** ``probes`` names internal signals (``"core.state"``); they are saved with the
  run, one-bit signals as digital traces ``REF/signal`` and wider ones as value steps.
* **Fallback.** Without Verilator the part uses ``fallback``, a Python block with the same pin
  names (``"blocks/rx.py:RxTop"``); :func:`cross_check` runs one bench through both.

Decision: vault/Milestones/M8-mixed-signal/Decisions/Digital - HDL co-simulation.md.
"""

from __future__ import annotations

import contextlib
import fnmatch
import glob
import os
import re
import warnings
from pathlib import Path

from quirket.core.block import Analog, Block, Bus, Digital, Param
from quirket.hdl.backend import BACKENDS, Port, Simulator, ToolMissing, backend
from quirket.hdl.io import pin_drive

__all__ = ["BACKENDS", "HDLBlock", "HDLModel", "Port", "Simulator", "ToolMissing",
           "cross_check", "hdl", "pin_drive"]

USE_ENV = "QUIRKET_HDL"  # "fallback": every HDL part uses its Python model (cross-checks)


def _bits(port: Port) -> list[str]:
    return [port.name] if port.width == 1 else [f"{port.name}[{k}]" for k in range(port.width)]


def norm(name: str) -> list[str]:
    """Spellings of a port, bit or KiCad pin name that are taken as the same name: lower case,
    no punctuation; a KiCad overbar ``~{RST}`` also matches ``rst_n`` / ``nrst``."""
    s = str(name)
    m = re.fullmatch(r"~\{(.*)\}", s) or re.fullmatch(r"[~/!](.*)", s)
    base = re.sub(r"[^0-9a-z]", "", (m.group(1) if m else s).lower())
    return [base + "n", "n" + base] if m else [base]


class HDLModel:
    """An HDL design as a part model. See the module text; :func:`hdl` makes one.

    ``top``: the top module. ``sources``: files or glob patterns, relative to ``root`` (the
    project folder; default the working folder). ``include``: include folders. ``params``:
    top-level parameter overrides; ``defines``: preprocessor defines; ``args``: extra
    simulator arguments. ``sim``: ``"verilator"``.

    ``pins``: ``{port or bit: board pin number}``. ``clocks``: ``{port: Hz}``, clocks made
    inside the part (no pin; the first rising edge half a period after t = 0). ``tie``:
    ``{port: value}``, inputs held constant (no pin). ``enables``: ``{output port: enable
    port}``, the output pins high impedance while the enable is 0 (``"~port"``: while it is
    1), for tristate and bidirectional pins (the input side is its own port on the same pin).

    ``streams``: ``{bus pin: {"dir": "in"|"out", "data": port, "valid": port, "ready": port,
    "last": port, "clock": port, "kind": text, "format": "bytes"|"int"}}``. An ``out`` stream
    sends a transfer of the words on ``data`` the design marks ``valid`` at rising ``clock``
    edges (one transfer per word, or per run of words up to ``last``); its ``ready`` input is
    held 1. An ``in`` stream feeds each transfer it receives word by word (bytes or a list of
    ints), raising ``valid`` and ``last`` on the final word, and a word is taken at a rising
    edge where ``ready`` (if given) is 1.

    ``probes``: internal signals to save with each run. ``io``: I/O standard of every pin,
    ``{"standard", "drive", "slew", "vcco"}`` (``vcco``: the supply pin outputs drive from),
    with ``{"pins": {pattern: {...}}}`` for pins that differ. ``supplies``: analog supply pins
    (bank supplies) the part has. ``t_co``: output delay after an input change (s).
    ``fallback``: a Block class with the same pins, or ``"file.py:Class"``.
    """

    def __init__(self, top, sources, sim="verilator", root=None, include=(), params=None,
                 defines=None, args=(), pins=None, clocks=None, tie=None, enables=None,
                 streams=None, probes=(), io=None, supplies=(), t_co=1e-9, fallback=None,
                 category="ic", confidence="assumed", x_value=0):
        self.top, self.sim = str(top), str(sim)
        self.root = Path(root) if root else Path.cwd()
        self.sources = [sources] if isinstance(sources, (str, Path)) else list(sources)
        self.include = [include] if isinstance(include, (str, Path)) else list(include)
        self.params, self.defines = dict(params or {}), dict(defines or {})
        self.args = list(args)
        self.pins = {str(k): str(v) for k, v in (pins or {}).items()}
        self.clocks = {str(k): float(v) for k, v in (clocks or {}).items()}
        self.tie = {str(k): int(v) for k, v in (tie or {}).items()}
        self.enables = {str(k): str(v) for k, v in (enables or {}).items()}
        self.streams = {str(k): dict(v) for k, v in (streams or {}).items()}
        self.probes = list(probes)
        self.io = dict(io or {})
        self.supplies = [str(s) for s in supplies]
        self.t_co = float(t_co)
        self.fallback = fallback
        self.category, self.confidence = category, confidence
        self.x_value = int(x_value)
        self._compiled = None
        self._classes: dict = {}

    def __repr__(self):
        return f"<HDLModel {self.top} ({self.sim})>"

    # files ---------------------------------------------------------------------------------
    def source_files(self) -> list[Path]:
        out: list[Path] = []
        for s in self.sources:
            pat = str(s) if Path(s).is_absolute() else str(self.root / s)
            hits = sorted(glob.glob(pat, recursive=True))
            if not hits:
                raise FileNotFoundError(f"HDL model {self.top}: no file matches {s!r} "
                                        f"(relative to {self.root})")
            out.extend(Path(h).resolve() for h in hits)
        return list(dict.fromkeys(out))

    def include_dirs(self) -> list[Path]:
        return [(Path(d) if Path(d).is_absolute() else self.root / d).resolve()
                for d in self.include]

    # compile -------------------------------------------------------------------------------
    def compile(self):
        """The compiled design (built once, then from the cache). ToolMissing without the
        simulator's toolchain."""
        if self._compiled is None:
            self._compiled = backend(self.sim)(self)
        return self._compiled

    @property
    def ports(self) -> dict[str, Port]:
        return self.compile().ports

    def available(self) -> bool:
        if self.sim == "verilator":
            from quirket.hdl import verilator

            return verilator.available()
        return self.sim in BACKENDS

    # blocks --------------------------------------------------------------------------------
    def _check(self, ports):
        known = set(ports)
        for what, names in (("clocks", self.clocks), ("tie", self.tie),
                            ("enables", list(self.enables) + [e.lstrip("~")
                                                              for e in self.enables.values()])):
            bad = [n for n in names if n not in known]
            if bad:
                raise ValueError(f"HDL model {self.top}: {what} names no port {bad[0]!r} "
                                 f"(ports: {', '.join(ports)})")
        for bus, s in self.streams.items():
            if s.get("dir") not in ("in", "out"):
                raise ValueError(f"stream {bus}: dir must be 'in' or 'out'")
            for role in ("data", "valid", "ready", "last", "clock"):
                p = s.get(role)
                if p is not None and p not in known:
                    raise ValueError(f"stream {bus}: {role} names no port {p!r}")
            for role in ("data", "valid", "clock"):
                if not s.get(role):
                    raise ValueError(f"stream {bus}: give its {role} port")

    def internal_ports(self) -> set[str]:
        """Ports that are not pins: clocks, ties, and every stream role."""
        out = set(self.clocks) | set(self.tie)
        for s in self.streams.values():
            out |= {s.get(r) for r in ("data", "valid", "ready", "last") if s.get(r)}
            if s["clock"] in self.clocks:
                out.add(s["clock"])
        return out

    def block_class(self, use: str = "auto") -> type:
        """The part's Block class: the HDL design (``use="hdl"``), its Python fallback
        (``"fallback"``), or the design when its simulator is installed and the fallback
        otherwise (``"auto"``; ``$QUIRKET_HDL=fallback`` forces the fallback)."""
        if use == "auto" and os.environ.get(USE_ENV, "").lower() == "fallback":
            use = "fallback"
        if use == "fallback" or (use == "auto" and not self.available()):
            if self.fallback is None:
                if use == "fallback":
                    raise ValueError(f"HDL model {self.top} has no Python fallback")
                raise ToolMissing(f"HDL model {self.top} needs {self.sim} (not installed) and "
                                  f"has no Python fallback model")
            if use == "auto":
                warnings.warn(f"{self.sim} is not installed: {self.top} runs its Python "
                              f"fallback model", stacklevel=2)
            return self._fallback_class()
        if use not in ("hdl", "auto"):
            raise ValueError(f"use={use!r}: 'auto', 'hdl' or 'fallback'")
        if "hdl" not in self._classes:
            self._classes["hdl"] = _hdl_class(self)
        return self._classes["hdl"]

    def _fallback_class(self):
        fb = self.fallback
        if isinstance(fb, str):
            from quirket.project import load_block_class

            fb = load_block_class(self.root, fb)
        return fb

    def block(self, ref: str, use: str = "auto", **kw) -> Block:
        """One instance: ``pin=net`` keywords (``**{"led[0]": "LED0"}`` for a bit)."""
        return self.block_class(use)(ref, **kw)

    def bind(self, ref: str, pins: dict, pin_names: dict | None = None, use="auto", **params):
        """Blocks for a board part: ``pins`` {board pin number: net}, ``pin_names`` {board pin
        number: pin name} (KiCad's). A pin goes to the port or bit ``self.pins`` maps to its
        number, else the one its name matches (see :func:`norm`)."""
        cls = self.block_class(use)
        by_name: dict[str, str] = {}
        for num, nm in (pin_names or {}).items():
            for key in norm(nm):
                by_name.setdefault(key, str(num))
        kw = {}
        explicit = {**{n: p.number for n, p in cls.pins().items() if p.number}, **self.pins}
        unmapped = []
        for name, pin in cls.pins().items():
            num = explicit.get(name)
            if num is None:
                num = next((by_name[k] for k in norm(name) if k in by_name), None)
            if num is None:
                if not isinstance(pin, Bus):
                    unmapped.append(name)
                continue
            net = pins.get(str(num))
            if net:
                kw[name] = net
        if unmapped:
            warnings.warn(f"{ref}: HDL pins with no board pin (left unconnected; an input "
                          f"reads {self.x_value}): {', '.join(unmapped[:12])}"
                          f"{' ...' if len(unmapped) > 12 else ''}", stacklevel=2)
        return [cls(ref, **kw, **params)]

    def pin_io(self, pin: str) -> dict:
        """Analog figures of one pin from ``io`` (see :mod:`quirket.hdl.io`)."""
        base = {k: v for k, v in self.io.items() if k != "pins"}
        for pat, over in (self.io.get("pins") or {}).items():
            if fnmatch.fnmatchcase(pin, pat) or fnmatch.fnmatchcase(pin.split("[")[0], pat):
                base.update(over)
        if not base:
            return {}
        vcco = base.pop("vcco", None)
        if base.get("standard") is None and not any(
                k in base for k in ("v_ih", "v_il", "r_oh", "r_ol", "t_out")):
            out = {}
        else:
            out = pin_drive(**{"standard": base.pop("standard", None), **base})
        if vcco:
            out["out_rail"] = vcco
        return out


def hdl(top, sources, sim="verilator", **kw) -> HDLModel:
    """An HDL part model (see :class:`HDLModel`)."""
    return HDLModel(top, sources, sim=sim, **kw)


# ---------------------------------------------------------------------------------------------
# the block


def _level_bit(level, x_value) -> int:
    if level in (1, "H"):
        return 1
    if level in (0, "L"):
        return 0
    return x_value


class HDLBlock(Block):
    """A running HDL design behind digital pins (made per design by :meth:`HDLModel.block_class`)."""

    model: HDLModel
    category = "ic"
    t_co = Param(1e-9, "s", "output delay after the input change that caused it (assumed)")

    def trust(self) -> str:
        return self.model.confidence

    def pin_io(self, pname: str) -> dict:
        return self.model.pin_io(pname)

    # wiring --------------------------------------------------------------------------------
    def handlers(self):
        yield from super().handlers()
        for pname in self._in_pins:
            yield pname, (lambda level, t, p=pname: self._on_pin(p, level))
        for bus, s in self.model.streams.items():
            if s["dir"] == "in":
                yield bus, (lambda txn, t, b=bus: self._on_txn(b, txn))

    def _setup(self):
        m = self.model
        self.close()  # a block run again starts from a fresh design
        self._sim = m.compile().instance(self.name)
        self._ports = m.ports
        self._in: dict[str, int] = {p.name: 0 for p in self._ports.values() if p.direction == "in"}
        self._in.update(m.tie)
        for s in m.streams.values():
            if s["dir"] == "out" and s.get("ready"):
                self._in[s["ready"]] = 1
        self._applied: dict[str, int | None] = dict.fromkeys(self._in)
        self._out: dict[str, int] = {}
        self._driven: dict[str, object] = {}
        self._queued = False
        self._fifo: dict[str, list] = {b: [] for b, s in m.streams.items() if s["dir"] == "in"}
        self._feeding: dict[str, tuple | None] = dict.fromkeys(self._fifo)
        self._words: dict[str, list] = {b: [] for b, s in m.streams.items() if s["dir"] == "out"}
        self._probes = []
        for name in m.probes:
            self._probes.append(self._sim.probe(name))
        self._probe_last: dict[str, int] = {}
        self._probe_hist: dict[str, list] = {p.name: [] for p in self._probes if p.width > 1}
        self._kernel.rewind_hooks.append(self._rewind)

    def _rewind(self, dt):
        for h in self._probe_hist.values():
            h[:] = [(max(0.0, t - dt), v) for t, v in h]

    async def process(self):
        self._setup()
        for pname in self._in_pins:
            if getattr(self, pname).connected:
                self._on_pin(pname, getattr(self, pname).value, run=False)
        self._eval()
        for port, f in self.model.clocks.items():
            self._clock(port, 0.5 / f)

    def _clock(self, port, half):
        k = self._kernel

        def tick():
            self._in[port] ^= 1
            self._eval()
            k.schedule(k.now + half, tick)

        k.schedule(k.now + half, tick)

    def _on_pin(self, pname, level, run=True):
        port, bit = self._bit_of[pname]
        v = self._in[port]
        b = _level_bit(level, self.model.x_value)
        v = (v | (1 << bit)) if b else (v & ~(1 << bit))
        if v == self._in[port]:
            return
        self._in[port] = v
        if run and not self._queued:  # every input change at this instant, then one eval
            self._queued = True
            self._kernel.schedule(self._kernel.now, self._eval)

    def _on_txn(self, bus, txn):
        d = txn.data
        if isinstance(d, (bytes, bytearray)):
            words = list(d)
        elif isinstance(d, str):
            words = list(d.encode())
        elif isinstance(d, (list, tuple)):
            words = [int(x) for x in d]
        elif d is None:
            words = []
        else:
            words = [int(d)]
        if words:
            self._fifo[bus].append(words)
            self._feed(bus)
            if not self._queued:
                self._queued = True
                self._kernel.schedule(self._kernel.now, self._eval)

    def _feed(self, bus):
        """Put the next word of stream ``bus`` on its ports (or drop valid)."""
        s = self.model.streams[bus]
        if self._feeding[bus] is None and self._fifo[bus]:
            self._feeding[bus] = (self._fifo[bus].pop(0), 0)
        cur = self._feeding[bus]
        if cur is None:
            self._in[s["valid"]] = 0
            if s.get("last"):
                self._in[s["last"]] = 0
            return
        words, i = cur
        self._in[s["data"]] = words[i]
        self._in[s["valid"]] = 1
        if s.get("last"):
            self._in[s["last"]] = int(i == len(words) - 1)

    # the step ------------------------------------------------------------------------------
    def _edges(self):
        """Streams whose clock rises in the pending inputs."""
        out = []
        for bus, s in self.model.streams.items():
            c = s["clock"]
            if self._applied.get(c) == 0 and self._in.get(c) == 1:
                out.append(bus)
        return out

    def _eval(self):
        self._queued = False
        m = self.model
        edges = self._edges()
        for bus in edges:  # sample the handshakes as they stood before the edge
            s = m.streams[bus]
            if s["dir"] == "out":
                if self._out.get(s["valid"]):
                    self._words[bus].append(self._out.get(s["data"], 0))
                    if not s.get("last") or self._out.get(s["last"]):
                        self._emit(bus)
            elif self._feeding[bus] is not None and (
                    not s.get("ready") or self._out.get(s["ready"])):
                words, i = self._feeding[bus]
                self._feeding[bus] = (words, i + 1) if i + 1 < len(words) else None
        self._apply()
        if edges:
            for bus in edges:
                if m.streams[bus]["dir"] == "in":
                    self._feed(bus)
            self._apply()
        self._read()

    def _apply(self):
        sim = self._sim
        for port, v in self._in.items():
            if self._applied.get(port) != v:
                sim.set(port, v)
                self._applied[port] = v
        sim.eval()
        for port in self._out_ports:
            self._out[port] = sim.get(port)

    def _emit(self, bus):
        s = self.model.streams[bus]
        words, self._words[bus] = self._words[bus], []
        width = self._ports[s["data"]].width
        fmt = s.get("format") or ("bytes" if width <= 8 else "int")
        if fmt == "bytes":
            data = bytes(w & 0xFF for w in words)
        else:
            data = words[0] if len(words) == 1 and not s.get("last") else list(words)
        getattr(self, bus).send(data, kind=s.get("kind", ""))

    def _read(self):
        now, t_co = self._kernel.now, float(self.t_co)
        en = self.model.enables
        for pname, (port, bit) in self._out_bits.items():
            v = (self._out[port] >> bit) & 1
            level = v
            if port in en:
                e = en[port]
                ev = self._out.get(e.lstrip("~"), 0)
                ew = self._ports[e.lstrip("~")].width
                on = (ev >> bit) & 1 if ew > 1 else ev & 1
                if e.startswith("~"):
                    on ^= 1
                level = v if on else "Z"
            if self._driven.get(pname) != level:
                self._driven[pname] = level
                getattr(self, pname).set(level, after=t_co)
        for p in self._probes:
            v = p.read()
            if self._probe_last.get(p.name) == v:
                continue
            self._probe_last[p.name] = v
            if p.width == 1:
                self._kernel.history[f"{self.name}/{p.name}"].append((now, v))
            else:
                self._probe_hist[p.name].append((now, v))

    # results -------------------------------------------------------------------------------
    def extra_signals(self, stop: float) -> dict:
        out = {}
        for name, h in getattr(self, "_probe_hist", {}).items():
            if not h:
                continue
            t, y = [], []
            for k, (tk, v) in enumerate(h):
                if k:
                    t.append(tk)
                    y.append(h[k - 1][1])
                t.append(tk)
                y.append(v)
            t.append(max(stop, h[-1][0]))
            y.append(h[-1][1])
            out[name] = (t, y, "")
        return out

    def close(self):
        sim = getattr(self, "_sim", None)
        if sim is not None:
            sim.close()
            self._sim = None

    def __del__(self):
        with contextlib.suppress(Exception):  # interpreter shutdown
            self.close()


def _hdl_class(model: HDLModel) -> type:
    ports = model.ports
    model._check(ports)
    internal = model.internal_ports()
    attrs: dict = {"model": model, "category": model.category, "confidence": model.confidence,
                   "__doc__": f"HDL part: module {model.top} ({model.sim})."}
    bit_of, in_pins, out_bits, out_ports = {}, [], {}, []
    for p in ports.values():
        if p.direction != "in":
            out_ports.append(p.name)
        if p.name in internal:
            continue
        for k, b in enumerate(_bits(p)):
            bit_of[b] = (p.name, k)
            if p.direction == "in":
                attrs[b] = Digital(number=model.pins.get(b))
                in_pins.append(b)
            else:
                attrs[b] = Digital(out=True, number=model.pins.get(b))
                out_bits[b] = (p.name, k)
    for bus in model.streams:
        if bus in attrs:
            raise ValueError(f"stream {bus!r} has the name of a port; name the Bus pin apart")
        attrs[bus] = Bus(number=model.pins.get(bus))
    for s in model.supplies:
        attrs[s] = Analog(number=model.pins.get(s))
    vcco = {model.io.get("vcco")} | {o.get("vcco") for o in (model.io.get("pins") or {}).values()}
    missing = sorted(v for v in vcco if v and v not in model.supplies)
    if missing:
        raise ValueError(f"HDL model {model.top}: io vcco {missing[0]!r} is not one of its "
                         f"supplies {model.supplies}")
    attrs.update(_bit_of=bit_of, _in_pins=in_pins, _out_bits=out_bits, _out_ports=out_ports)
    attrs["t_co"] = Param(model.t_co, "s", "output delay after the input change that caused it")
    name = "HDL_" + re.sub(r"\W", "_", model.top)
    return type(name, (HDLBlock,), attrs)


# ---------------------------------------------------------------------------------------------
# cross-check


def cross_check(build, stop: float, nets=None, tol: float = 0.0, **run) -> dict:
    """Run one bench through a part's HDL and its Python fallback and compare the logic.

    ``build(use)`` returns the circuit with the part made by ``model.block_class(use)`` (or
    ``model.block(..., use=use)``), ``use`` being ``"hdl"`` or ``"fallback"``. ``nets``: the
    digital nets to compare (default every net both runs saw). Two nets agree when they hold
    the same levels in the same order, each change within ``tol`` seconds. Returns
    ``{"ok", "nets", "mismatches": {net: text}, "runs": (hdl result, fallback result)}``."""
    res = {use: build(use).run(stop, **run) for use in ("hdl", "fallback")}
    hh, hf = res["hdl"].kernel.history, res["fallback"].kernel.history
    names = sorted(nets) if nets is not None else sorted(
        n for n in set(hh) & set(hf) if "/" not in n)
    bad = {}
    for n in names:
        a, b = _changes(hh.get(n, [])), _changes(hf.get(n, []))
        if [v for _, v in a] != [v for _, v in b]:
            bad[n] = f"levels differ: hdl {[v for _, v in a][:8]} vs fallback {[v for _, v in b][:8]}"
            continue
        worst = max((abs(x - y) for (x, _), (y, _) in zip(a, b, strict=True)), default=0.0)
        if worst > tol:
            bad[n] = f"edge times differ by up to {worst:.3g} s (tolerance {tol:.3g} s)"
    return {"ok": not bad, "nets": names, "mismatches": bad,
            "runs": (res["hdl"], res["fallback"])}


def _changes(h):
    out = []
    for t, v in h:
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out
