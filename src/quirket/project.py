"""A board simulation described by a ``quirket.toml`` next to the KiCad project (M3).

The schematic says what is on the board; this file says what the schematic cannot: supplies,
what plugs into each connector (fixtures), the stimulus, part parameter overrides and the run
length. Example (rev C, abridged)::

    [board]
    kicad = "rs422_uart_revC.kicad_pro"      # or netlist = "....net"
    pcb = "rs422_uart_revC.kicad_pcb"        # optional; used by the cross-check and the viewer

    [[supply]]
    name = "V5"
    net = "+5V"
    volts = 5.0

    [params.U1]                              # part parameter overrides by reference
    baud = 115200

    [[fixture]]                              # what is always plugged in (here the Mega)
    type = "arduino_mega"                    # a library fixture, or "file.py:function"
    part = "A1"

    [bench.prbs_loopback]                    # a test bench: stimulus and test equipment
    [bench.prbs_loopback.stimulus.MEGA]      # firmware for an MCU block
    type = "uart_prbs"                       # or "file.py:function" -> the part's params
    bytes = 4
    start = 20e-6
    [[bench.prbs_loopback.fixture]]          # one per connector channel
    type = "rs422_far_end"
    channel = 1
    tx = ["TX1_A", "TX1_B"]
    rx = ["RX1_A", "RX1_B"]
    cable_m = 10

    [run]
    stop = "auto"                            # or seconds
    record = "all"
    bench = "prbs_loopback"                  # the bench a test uses when it names none

Benches (see :mod:`quirket.bench`) also drive nets (DC, PWL, clock, bits, UART) and set part
parameters for the run; every app test picks one.

    [layout]                                 # optional, off without it (M5 stage C)
    nets = ["TX*", "RX*"]                    # routed traces as RLC cells; "all" = every signal net
    power = ["+5V"]                          # plane + tracks as DC resistance between pins
    coupling = true                          # side-by-side traces as coupled cells (stage D)
    vias = true                              # vias as barrel R, L and pad capacitance (stage D)
    plane_ac = true                          # power planes as cavities over GND in AC (PDN)

    [rf]                                     # optional (M6 stage D)
    board_lines = true                       # RF-only [layout] nets as distributed lines
    outside = "hold"                         # S-parameter data asked for outside its range:
                                             # "hold" its edge values and flag (default) or "error";
                                             # per part: [blocks] FL1 = { ..., outside = "error" }

``load(path)`` returns a :class:`Project`; ``Project.build()`` the circuit, ``Project.run()`` the
result (and saves it with ``quirket.results.save`` when given a path).
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from quirket.blocks import Resistor, VSource
from quirket.bridges import TwistedPair
from quirket.digital import UartRx, UartTx, prbs_bytes
from quirket.io.kicad import build_circuit, read_netlist, read_project
from quirket.library import (
    adapt_logic_inputs,
    bridge_analog_inputs,
    bridge_analog_outputs,
    bridge_pull_resistors,
    default_rules,
    tie_rail_inputs,
)
from quirket.parts.ti import AM26C31, AM26C32

# ---------------------------------------------------------------------------------------------
# fixtures: what plugs into a connector. These two are library fixtures; a project defines its
# own as a function in its folder (``type = "fixtures.py:my_fixture"``), called the same way.


def rs422_far_end(board, channel: int, tx, rx, baud=115_200, cable_m=10.0,
                  cable_model="lossless", data=None, supply="VCC_FAR", idle=25e-6,
                  termination=120.0, bias=1e3, **_):
    """Far board on one RS-422 channel: cable from our TX pair into a 120 ohm + 1 k biased
    AM26C32 and UART decoder; an AM26C31 + UART source driving a cable into our RX pair."""
    ch = channel
    f = f"F{ch}"
    if tx:
        board.add(TwistedPair(f"W{ch}T", a1=tx[0], b1=tx[1], a2=f"{f}_RA", b2=f"{f}_RB",
                              length=cable_m, model=cable_model))
        board.add(Resistor(f"{f}RT", f"{f}_RA", f"{f}_RB", termination))
        board.add(Resistor(f"{f}RB1", supply, f"{f}_RA", bias))
        board.add(Resistor(f"{f}RB2", f"{f}_RB", "GND", bias))
        board.add(AM26C32(f"{f}U2", A=f"{f}_RA", B=f"{f}_RB", Y=f"{f}_RXD", VCC=supply,
                          GND="GND"))
        board.add(UartRx(f"{f}RX", RXD=f"{f}_RXD", baud=baud))
    if rx:
        board.add(UartTx(f"{f}TX", TXD=f"{f}_TXD", baud=baud, data=data or b"", idle=idle))
        board.add(AM26C31(f"{f}U1", A=f"{f}_TXD", Y=f"{f}_TA", Z=f"{f}_TB", VCC=supply,
                          GND="GND"))
        board.add(TwistedPair(f"W{ch}R", a1=f"{f}_TA", b1=f"{f}_TB", a2=rx[0], b2=rx[1],
                              length=cable_m, model=cable_model))


def arduino_mega(board, part: str, channels, project=None, params=None, name="MEGA",
                 supply="+5V", baud=115_200, gpio=None, **_):
    """An Arduino Mega 2560 under a shield: an ATmega2560 block wired to the nets of the
    shield's header component ``part`` by Arduino pin name. ``channels`` lists (TX pin, RX pin)
    per channel, e.g. ``[["D18", "D19"], ["D30", "A8"]]``; pairs on a hardware USART use it, any
    other pair becomes a soft UART. ``gpio`` maps other Arduino pins to what the sketch does
    with them: ``"input"`` (the reset state: not driven), ``"high"`` / ``"low"``, or a list of
    ``[time, level]`` steps, e.g. ``{D40 = [[0, "high"], [60e-6, "low"]]}``. The MCU's VCC goes
    on ``supply``."""
    from quirket.parts.microchip import MEGA_PINS, ATmega2560

    pins = project.netlist.components[part].pins
    from quirket.io.kicad import net_name

    net = {k: net_name(v) for k, v in pins.items()}
    kw: dict = {"VCC": supply, "GND": "GND"}
    soft, order = [], []
    for tx_name, rx_name in channels:
        tx, rx = MEGA_PINS[tx_name], MEGA_PINS[rx_name]
        kw[tx], kw[rx] = net.get(tx_name), net.get(rx_name)
        if tx.startswith("TXD") and rx == "RXD" + tx[3:]:
            order.append("USART" + tx[3:])
        else:
            order.append(f"SOFT{len(soft)}")
            soft.append((tx, rx))
    levels = {"high": 1, "low": 0, "input": "input", 1: 1, 0: 0}
    port_gpio = {}
    for ard, spec in (gpio or {}).items():
        port = MEGA_PINS[ard]
        kw[port] = net.get(ard)
        if isinstance(spec, list):
            port_gpio[port] = [(float(t), levels[lv]) for t, lv in spec]
        else:
            port_gpio[port] = levels[spec]
    p = dict((params or {}).get(name, {}))
    p.setdefault("baud", baud)
    if port_gpio:
        p.setdefault("gpio", port_gpio)
    board.add(ATmega2560(name, soft_pins=tuple(soft), channel_order=tuple(order), **kw, **p))


def _node(project, net):
    return project.port_node(net) if project is not None else net


def potentiometer(board, top, wiper, bottom="GND", r=10e3, position=0.5, name="POT",
                  project=None, **_):
    """An off-board potentiometer on a connector (a volume or gain knob): track ``r`` from
    ``bottom`` to ``top``, the wiper at ``position`` (0 bottom, 1 top). Nets or ``REF.PIN``."""
    from quirket.blocks import Potentiometer

    board.add(Potentiometer(name, a=_node(project, bottom), w=_node(project, wiper),
                            b=_node(project, top), r=float(r), position=float(position)))


def resistor(board, a, b="GND", r=50.0, name="RLOAD", project=None, **_):
    """An off-board resistor between two nets or connector pins (a speaker, a load)."""
    board.add(Resistor(name, _node(project, a), _node(project, b), float(r)))


FIXTURES = {"rs422_far_end": rs422_far_end, "arduino_mega": arduino_mega,
            "potentiometer": potentiometer, "resistor": resistor}


def load_block_class(root: Path, spec: str):
    """``"blocks/thing.py:Thing"`` (a file under the project, relative to ``root``) or
    ``"package.module:Thing"``: the block class it names."""
    import importlib.util

    from quirket import trust

    where, _, cls = spec.rpartition(":")
    if not where or not cls:
        raise ValueError(f"{spec!r}: expected 'file.py:Class' or 'module:Class'")
    if where.endswith(".py"):
        f = (Path(root) / where).resolve()
        trust.require_file(f, root)
        mod_name = "quirket_project_" + "_".join(f.with_suffix("").parts[-3:]).replace("-", "_")
        spec_ = importlib.util.spec_from_file_location(mod_name, f)
        if spec_ is None or spec_.loader is None:
            raise ValueError(f"cannot load {f}")
        mod = importlib.util.module_from_spec(spec_)
        import sys

        sys.modules[mod_name] = mod  # so inspect (the app's code view) finds its source
        spec_.loader.exec_module(mod)
    else:
        return trust.load_module_attr(spec, root)
    return getattr(mod, cls)


def _entry(ent) -> dict:
    """A ``[blocks]`` entry as a table: a bare string is a block (``"file.py:Class"``) or
    ``"skip"``."""
    if isinstance(ent, str):
        return {"skip": "skipped in the project"} if ent == "skip" else {"block": ent}
    return dict(ent)


def bench_blocks_table(top: dict, bench: dict) -> dict:
    """``[blocks]`` as one bench sees it: the bench's ``[bench.NAME.blocks]`` entries replace the
    project's, part by part (an assembly option: a part fitted on one build and not on
    another), and ``REF = "default"`` drops the project's entry so the usual rules map the
    part again (a link the project leaves out, fitted on this bench)."""
    out = dict(top)
    for ref, ent in bench.items():
        if ent == "default":
            out.pop(ref, None)
        else:
            out[ref] = ent
    return out


def project_block_rules(root: Path, table: dict, params: dict, jumpers=()) -> list:
    """Mapping rules for ``[blocks]`` in quirket.toml, checked before every other rule (M7).
    Each part reference takes one of:

    - ``U5 = "blocks/u5.py:MyPart"`` or ``{ block = "...", params = {...} }``: a block class
      (a project file or ``module:Class``), pins wired by the number each pin declares, or by
      ``pins = { P1 = "3", ... }`` (block pin name = board pin number) for a generic block;
    - ``U5 = { part = "AM26C31" }``: an entry of Quirket's part library, whatever its value
      field says; a generic type (``LDO``, ``TVS``, ``ESD``) takes ``params`` from the part's
      data sheet and ``pins = { VIN = "1", ... }`` (block pin = board pin number) for its
      package;
    - ``U5 = { touchstone = "u5.s2p", ports = { "1" = "3", "2" = "6" } }``: an S-parameter
      block, port k on the part pin given (referenced to GND). Without ``ports``, the pin-out
      the file's header states ("PORT-1= PIN 4"), else port k on pin k. A two-port
      amplifier takes ``bias = { pin = "8", idd = 0.06, v_on = 4.5, v_off = 2.0 }``: its gain
      follows the DC on that pin (which may be its RF output, fed through a bias choke) and it
      draws ``idd`` there, at ``v_idd`` (the sheet's operating VDD) with an optional slope
      ``didd_dv`` and ``tc_idd`` (:class:`~quirket.rf.RFAmp`); ``net = "+5V"`` instead of ``pin``
      when the data already holds the bias network (an eval board's choke) and the board's
      rail feeds it;
    - ``U5 = { hdl = { top = "rx_top", sources = ["rtl/*.sv"] }, io = {...}, pins = {...} }``:
      an FPGA or CPLD run from its HDL (:mod:`quirket.hdl`; the ``hdl`` table takes
      :class:`~quirket.hdl.HDLModel`'s settings, ``sim`` default ``"verilator"``), ports on
      the pins whose KiCad names match them unless ``pins`` (port or bit = board pin number)
      says otherwise;
    - ``U5 = "skip"`` or ``{ skip = "reason" }``: left out of the simulation on purpose;
    - ``L1 = { covered_by = "U2" }``: L1 is already inside U2's model (an S-parameter file
      measured on an eval board with its bias choke, match and DC block, say). A covered part
      across ground or a supply is left out; one in series joins its two nets (see
      :func:`covered_merges`).
    """
    from quirket.io.kicad import Rule
    from quirket.library import LIBRARY, bind_by_number

    ents = {ref: _entry(e) for ref, e in table.items()}

    def covered(c, p):
        if c.ref in jumpers:  # in series between nets modelled as copper: keep both nets
            from quirket.library import JUMPER_R

            a, b = [n for n in dict.fromkeys(p.values()) if n][:2]
            return [Resistor(c.ref, a, b, JUMPER_R)]
        return f"inside {ents[c.ref]['covered_by']}'s model"

    def has(key):
        return lambda c: key in ents.get(c.ref, {})

    def block(comp, pins):
        ent = ents[comp.ref]
        cls = load_block_class(root, ent["block"])
        extra = {**ent.get("params", {}), **params.get(comp.ref, {})}
        return bind_by_number(cls, comp.ref, pins, pin_map=ent.get("pins"), **extra)

    def part(comp, pins):
        ent = ents[comp.ref]
        lib = LIBRARY.get(str(ent["part"]).upper())
        if lib is None:
            raise ValueError(f"no part {ent['part']!r} in the part library")
        kw = {**ent.get("params", {}), **params.get(comp.ref, {})}
        if "pins" in ent:  # a generic type's pins on this package's numbers
            if not getattr(lib.make, "takes_pins", False):
                raise ValueError(f"{comp.ref}: part {ent['part']!r} has fixed pin numbers; "
                                 "pins = {...} is for generic types (LDO, TVS, ESD)")
            kw["pin_map"] = ent["pins"]
        return lib.make(comp.ref, pins, **kw)

    def sparams(comp, pins):
        from quirket.rf import SParams, touchstone

        ent = ents[comp.ref]
        f = (Path(root) / ent["touchstone"]).resolve()
        ports = {str(k): str(v) for k, v in ent.get("ports", {}).items()}
        net = touchstone.read(f)
        n = net.n_ports
        if not ports:  # the pin-out the file's header states, else port k on pin k
            stated = touchstone.pinout(net.comments)
            whole = sorted(stated, key=int) == [str(k) for k in range(1, n + 1)]
            ports = stated if whole else {str(k): str(k) for k in range(1, n + 1)}
        if sorted(ports, key=int) != [str(k) for k in range(1, n + 1)]:
            raise ValueError(f"{f.name} has {n} ports; give a pin for each of 1..{n}")
        bad = [p for p in ports.values() if p not in pins or not pins[p]]
        if bad:
            raise ValueError(f"pin {bad[0]} of {comp.ref} is not on a net")
        if "bias" in ent:  # an amplifier whose gain follows the DC on its supply pin
            from quirket.rf import RFAmp

            bias = {k: v for k, v in dict(ent["bias"]).items()}
            pin, on_net = str(bias.pop("pin", "")), bias.pop("net", None)
            if n != 2:
                raise ValueError(f"{comp.ref}: bias = {{...}} is for a two-port amplifier")
            if on_net is not None:  # the bias network is inside the data: the board's rail
                vdd = str(on_net)
            elif pins.get(pin):
                vdd = pins[pin]
            else:
                raise ValueError(f"{comp.ref}: bias needs pin = (a pin on a net) or net = ...")
            return [RFAmp(comp.ref, net, inp=pins[ports["1"]], out=pins[ports["2"]],
                          vdd=vdd, **bias)]
        return [SParams(comp.ref, net, **{f"port{k}": pins[p] for k, p in ports.items()})]

    def hdl_part(comp, pins):
        from quirket import trust
        from quirket.hdl import hdl

        ent = ents[comp.ref]
        spec = dict(ent["hdl"])
        if "top" not in spec or "sources" not in spec:
            raise ValueError(f"{comp.ref}: hdl needs top and sources")
        model = hdl(root=root, pins=ent.get("pins"), io=ent.get("io"), **spec)
        for f in model.source_files():
            trust.require_file(f, root)
        extra = {**ent.get("params", {}), **params.get(comp.ref, {})}
        return model.bind(comp.ref, pins, pin_names=comp.pin_names, **extra)

    return [Rule("skipped in the project", has("skip"), lambda c, p: str(ents[c.ref]["skip"])),
            Rule("HDL model", has("hdl"), hdl_part),
            Rule("covered by another model", has("covered_by"), covered),
            Rule("part library", has("part"), part),
            Rule("S-parameters", has("touchstone"), sparams),
            Rule("project block", has("block"), block)]


def covered_merges(nl, table: dict, rails: set[str], apart=(), jumpers=None) -> dict[str, str]:
    """Nets to join for the ``covered_by`` entries of ``[blocks]``: {dropped: kept} in raw
    netlist names. A covered part with two signal nets (neither ground nor a supply in
    ``rails``) is in series inside the covering part's model, so its two nets are one node; the
    net on the covering part's side is dropped, since that part's model ends at the far side.
    A covered part across ground or a rail just goes (its own rule leaves it out). When either
    net is in ``apart`` (nets modelled as copper), the nets stay apart and the part's reference
    goes in ``jumpers`` instead: its rule then joins them through a jumper resistance."""
    from quirket.io.kicad import net_name

    merges: dict[str, str] = {}
    for ref, ent in table.items():
        by = _entry(ent).get("covered_by")
        if by is None:
            continue
        if ref not in nl.components or by not in nl.components:
            raise ValueError(f"[blocks] {ref}: covered_by {by!r}: both must be parts on the board")
        raw = [n for n in nl.components[ref].pins.values() if n]
        sig = list(dict.fromkeys(n for n in raw if net_name(n) not in rails))
        if len(sig) < 2:
            continue
        if len(sig) > 2:
            raise ValueError(f"[blocks] {ref}: covered_by only handles two-terminal parts")
        mine = {net_name(n) for n in nl.components[by].pins.values() if n}
        near = [n for n in sig if net_name(n) in mine]
        if len(near) != 1:
            raise ValueError(f"[blocks] {ref}: covered_by {by!r} needs exactly one of its nets "
                             f"({', '.join(sig)}) on {by}")
        far = sig[1 - sig.index(near[0])]
        if net_name(near[0]) in apart or net_name(far) in apart:
            if jumpers is not None:
                jumpers.add(ref)
            continue
        merges[near[0]] = merges.get(far, far)
    return merges


def merge_nets(nl, merges: dict[str, str]):
    """A copy of ``nl`` with each net in ``merges`` renamed to the net it joins."""
    from quirket.io.kicad import Component, Netlist

    if not merges:
        return nl
    comps = {r: Component(c.ref, c.value, c.footprint, c.lib, c.part, dict(c.fields),
                          {p: merges.get(n, n) for p, n in c.pins.items()})
             for r, c in nl.components.items()}
    nets: dict[str, list] = {}
    for n, nodes in nl.nets.items():
        nets.setdefault(merges.get(n, n), []).extend(nodes)
    return Netlist(nl.source, comps, nets, nl.comment)


def project_block_rule(root: Path, table: dict, params: dict):
    """The block-file rule of :func:`project_block_rules` (kept for callers that want one)."""
    return project_block_rules(root, table, params)[-1]


def uart_prbs_firmware(data: dict[int, bytes], start: float):
    """MCU firmware: after ``start`` seconds, write ``data[ch]`` on each of its channels."""

    async def firmware(mcu):
        await mcu.delay(start)
        for ch, u in enumerate(mcu.channels(), start=1):
            if ch in data:
                u.write(data[ch])

    return firmware


# ---------------------------------------------------------------------------------------------
@dataclass
class Project:
    path: Path
    config: dict
    netlist: object = None
    rows: list = field(default_factory=list)
    data: dict = field(default_factory=dict)
    baud: float = 115_200
    stop_auto: float = 0.0
    layout: object = None  # LayoutReport when routed traces were inserted (M5 stage C)
    layout_override: object = None  # dict replacing [layout] (CLI --layout), {} turns it off
    bench_name: str | None = None  # the test bench to build with (blank: [run] bench, else none)
    supply_settings: dict = field(default_factory=dict)  # {supply name or net: volts or {pwl}}: over the bench's, one run
    bench: object = None  # the Bench the last build used
    fixture_types: object = None  # keep only these fixture types (a system's links replace the rest)
    fixtures: list = field(default_factory=list)  # the fixtures the last build attached
    stimulus: dict = field(default_factory=dict)  # the stimulus the last build used
    setup: object = None  # f(circuit), called on the built circuit before a run (a user test's)
    bench_blocks: list = field(default_factory=list)  # the drive blocks the bench added
    pin_nets: dict = field(default_factory=dict)  # {(ref, pin): net} of the last build

    @property
    def root(self) -> Path:
        return self.path.parent

    def file(self, key: str) -> Path | None:
        b = self.config.get("board", {})
        return self.root / b[key] if key in b else None

    def schematic(self) -> Path | None:
        """The root ``.kicad_sch`` beside [board] kicad or pcb, if there is one."""
        for key in ("kicad", "pcb"):
            f = self.file(key)
            if f is not None and f.with_suffix(".kicad_sch").exists():
                return f.with_suffix(".kicad_sch")
        return None

    def schematic_notes(self) -> dict:
        """Free text on the schematic and the part each note sits beside
        (:func:`quirket.io.kicad.schematic_notes`); empty without a KiCad 6+ schematic."""
        from quirket.io.kicad import schematic_notes

        sch = self.schematic()
        return schematic_notes(sch) if sch else {"parts": {}, "sheets": {}}

    def read_netlist(self):
        src = self.file("kicad") or self.file("netlist")
        if src is None and self.config.get("board", {}).get("netlist_from_pcb") and self.file("pcb"):
            from quirket.io.kicad_pcb import netlist_from_pcb

            return netlist_from_pcb(self.file("pcb"))
        if src is None:
            raise ValueError(f"{self.path}: [board] needs kicad = ..., netlist = ... or "
                             "pcb = ... with netlist_from_pcb = true")
        return read_project(src) if src.suffix != ".net" else read_netlist(src)

    def build(self):
        cfg = self.config
        self.netlist = self.read_netlist()
        params = {ref: dict(p) for ref, p in cfg.get("params", {}).items()}
        from quirket.bench import apply_drives, pick

        self.bench = bench = pick(cfg, self.bench_name)
        self.bench_blocks = []
        if bench is not None:
            for ref, p in bench.params.items():
                params.setdefault(ref, {}).update(p)
        self.stimulus = stimulus = {**cfg.get("stimulus", {}), **(bench.stimulus if bench else {})}
        fixtures = [*cfg.get("fixture", []), *(bench.fixture if bench else [])]
        if self.fixture_types is not None:
            fixtures = [f for f in fixtures if f["type"] in self.fixture_types]
        self.fixtures = fixtures
        start_end = 0.0
        for ref, st in stimulus.items():
            kind = str(st.get("type"))
            if ":" in kind:  # the project's own: f(project=..., **table) -> the part's params
                kw = {k: v for k, v in st.items() if k != "type"}
                got = load_block_class(self.root, kind)(project=self, **kw) or {}
                params.setdefault(ref, {}).update(got)
                start_end = max(start_end, float(got.get("stop_after", 0.0)))
                continue
            if kind != "uart_prbs":
                raise ValueError(f"stimulus for {ref}: unknown type {kind!r}; give uart_prbs "
                                 "or a function of the project's ('file.py:function')")
            n_bytes, start = int(st.get("bytes", 4)), float(st.get("start", 20e-6))
            channels = st.get("channels", list(range(1, 9)))
            self.data = {ch: prbs_bytes(n_bytes, seed=0x11 * ch) for ch in channels}
            params.setdefault(ref, {})["firmware"] = uart_prbs_firmware(self.data, start)
            self.baud = float(params[ref].get("baud", self.baud))
            start_end = max(start_end, start + (n_bytes * 10 + 4) / self.baud * 1.03)
        name = cfg.get("board", {}).get("name", self.root.name)
        lay_nets, lay_power, lay_opts, pcb = self._layout_plan()
        netlist = self.netlist
        rails = {"GND", *(s["net"] for s in cfg.get("supply", []))}
        jumpers: set[str] = set()
        self.blocks_table = table = bench_blocks_table(cfg.get("blocks", {}),
                                                       bench.blocks if bench else {})
        merges = covered_merges(netlist, table, rails,
                                apart=set(lay_nets or []) | set(lay_power or []), jumpers=jumpers)
        rules = default_rules(params=params)
        if table:
            rules = project_block_rules(self.root, table, params, jumpers) + rules
        from quirket.library import zero_ohm_merges

        links = zero_ohm_merges(merge_nets(netlist, merges), skip=set(table),
                                apart=set(lay_nets or []) | set(lay_power or []))
        merges = {d: links.get(k, k) for d, k in merges.items()} | links
        if merges:
            from quirket.io.kicad import net_name

            joined = {net_name(n) for n in (*merges, *merges.values())}
            laid = joined & (set(lay_nets or []) | set(lay_power or []))
            if laid:
                raise ValueError(f"covered_by joins {sorted(laid)}, which [layout] models as "
                                 "copper; leave those nets out of [layout]")
            netlist = merge_nets(netlist, merges)
        from quirket.io.kicad import net_name as _qnet

        self.pin_nets = {(r, p): _qnet(n) for r, c in netlist.components.items()
                         for p, n in c.pins.items() if n}
        if lay_nets or lay_power:
            from quirket.layout.netlist import split_netlist

            netlist = split_netlist(netlist, set(lay_nets) | set(lay_power))
        circuit, self.rows = build_circuit(netlist, rules, name=name)
        self.notes = self.schematic_notes()
        for row in self.rows:
            row.notes = self.notes.get("parts", {}).get(row.ref, [])
        self.layout = None
        if lay_nets or lay_power:
            from quirket.layout.netlist import apply_layout

            cache = self._line_cache(pcb)
            n0 = len(cache)
            self.layout = apply_layout(circuit, self.rows, self.netlist, pcb, lay_nets,
                                       lay_opts, power=lay_power, cache=cache)
            if len(cache) > n0:
                self._save_line_cache(cache)
            if (cfg.get("rf") or {}).get("board_lines", False):
                from quirket.rf.board import distribute  # M6 stage D: RF nets as lines

                distribute(circuit, self.layout, pcb, cache=cache)
        from quirket.bench import apply_supplies

        settings = {**(bench.supply if bench else {}), **self.supply_settings}
        where = f"bench {bench.name!r}" if bench is not None and bench.supply else "supply"
        for s in apply_supplies(cfg.get("supply", []), settings, where):
            pts = s["pts"]
            circuit.add(VSource(s["name"], p=s["net"], n=s.get("ref", "GND"),
                                **({"dc": pts[0][1]} if len(pts) == 1 else {"pwl": pts})))
        for fx in fixtures:
            kw = dict(fx)
            kind = kw.pop("type")
            if ":" in kind:  # the project's own fixture: f(circuit, project=, params=, **table)
                fn = load_block_class(self.root, kind)
            elif kind in FIXTURES:
                fn = FIXTURES[kind]
            else:
                raise ValueError(f"unknown fixture type {kind!r}; library: {sorted(FIXTURES)}, "
                                 "or a function of the project's ('file.py:function')")
            if "channel" in kw:
                kw.setdefault("data", self.data.get(int(kw["channel"])))
            kw.setdefault("baud", self.baud)
            fn(circuit, project=self, params=params, **kw)
        for fx in fixtures:
            ref = fx.get("part")
            for row in self.rows:
                if ref and row.ref == ref and not row.blocks:
                    row.rule = "fixture"
                    row.flag = f"header for the {fx['type']} fixture, which attaches here"
        if bench is not None:
            start_end = max(start_end, bench.last_event())
            run_stop = cfg.get("run", {}).get("stop", "auto")
            until = bench.stop or (start_end + 20e-6 if run_stop == "auto" else float(run_stop))
            self.bench_blocks = apply_drives(circuit, bench, until, self.copper_nodes(),
                                             pins=self.pin_names())
        rails = ("GND", *(s["net"] for s in cfg.get("supply", [])))
        # a regulator's output is a rail as much as a bench supply is (blocks name such pins)
        made = [blk._nets.get(pn) for blk in circuit.blocks.values()
                for pn in getattr(blk, "RAIL_PINS", ())]
        rails = (*rails, *sorted({n for n in made if n} - set(rails)))
        if self.layout is not None:  # a power net's pin nodes are rails too
            rails = (*rails, *sorted(self.layout.power_nodes - set(rails)))
        self.ties = tie_rail_inputs(circuit, rails)
        self.logic_inputs = adapt_logic_inputs(circuit)
        self.drive_outputs = bridge_analog_outputs(circuit, rails)
        self.read_inputs = bridge_analog_inputs(circuit)
        self.pulls = bridge_pull_resistors(circuit, rails)
        for row in self.rows:
            if row.ref in self.pulls:
                row.rule = "pull (digital)"
        self.stop_auto = start_end + 20e-6
        from quirket.rf import outside as rf_outside

        rf_outside.apply(circuit, (cfg.get("rf") or {}).get("outside", rf_outside.PROJECT_DEFAULT),
                         {ref: _entry(e)["outside"] for ref, e in table.items()
                          if "outside" in _entry(e)})
        circuit.data = self.data
        return circuit

    LINE_CACHE_VERSION = 1  # bump when the cross-section solver or its settings change

    def _line_cache_path(self):
        return self.root / "runs" / "layout_lines.json"

    def _line_cache(self, pcb) -> dict:
        """Solved cross-sections from earlier runs of this board (same stackup), if any."""
        import json

        from quirket.layout.stackup import LineParams, Stackup

        self._stackup_key = Stackup.from_pcb(pcb).key()
        try:
            d = json.loads(self._line_cache_path().read_text())
        except (OSError, ValueError):
            return {}
        if d.get("version") != self.LINE_CACHE_VERSION or d.get("stackup") != self._stackup_key:
            return {}
        import numpy as np

        from quirket.layout.xsection import MatrixResult

        def tup(x):
            return tuple(tup(y) for y in x) if isinstance(x, list) else x

        out = {tup(e["key"]): LineParams(**e["params"]) for e in d.get("lines", [])}
        for e in d.get("matrices", []):  # coupled cross-sections (stage D)
            out[tup(e["key"])] = MatrixResult(np.array(e["c"]), np.array(e["c_air"]), e["nodes"])
        return out

    def _save_line_cache(self, cache: dict):
        import dataclasses
        import json

        from quirket.layout.stackup import LineParams
        from quirket.layout.xsection import MatrixResult

        path = self._line_cache_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "version": self.LINE_CACHE_VERSION, "stackup": self._stackup_key,
                "lines": [{"key": list(k), "params": dataclasses.asdict(v)}
                          for k, v in cache.items() if isinstance(v, LineParams)],
                "matrices": [{"key": list(k), "c": v.c.tolist(), "c_air": v.c_air.tolist(),
                              "nodes": v.nodes}
                             for k, v in cache.items() if isinstance(v, MatrixResult)]}))
        except OSError:
            pass  # a read-only checkout still runs, only slower

    def _layout_plan(self):
        """Nets to model: ([signal nets], [power nets], options, pcb), or Nones when off.

        Off unless the project has a ``[layout]`` table (or ``layout_override``) and a PCB.
        Decision: vault/Milestones/M5-layout/Decisions/Layout - traces in the netlist.md.
        """
        from quirket.layout.netlist import LayoutOptions

        cfg = self.layout_override if self.layout_override is not None else \
            self.config.get("layout")
        opts = LayoutOptions.from_config(cfg)
        if opts is None:
            return None, None, None, None
        pcb_path = self.file("pcb")
        if pcb_path is None:
            raise ValueError(f"{self.path}: [layout] needs [board] pcb = ...")
        from quirket.io.kicad import net_name
        from quirket.io.kicad_pcb import read_pcb

        pcb = read_pcb(pcb_path)
        from quirket.layout.stackup import (
            read_stackup_file,
            read_stackup_options,
            stackup_options,
        )

        shape = {}
        if opts.stackup:  # the stackup the fab confirmed, over the board file's
            pcb.stackup = read_stackup_file(self.root / opts.stackup)
            pcb.stackup_source = opts.stackup
            shape = read_stackup_options(self.root / opts.stackup)
        shape.update(stackup_options(cfg, "[layout]"))  # mask_fill, etch: [layout] over the file
        pcb.mask_fill, pcb.etch = shape.get("mask_fill"), shape.get("etch", 0.0)
        routed = sorted({net_name(t.net) for t in pcb.tracks if t.net})
        supplies = {s["net"] for s in self.config.get("supply", [])}
        planes = {net_name(z.net) for z in pcb.zones if z.net}
        signal = opts.select(routed, supplies | planes)
        power = opts.select(sorted(supplies | planes), set(), opts.power) if opts.power else []
        return signal, power, opts, pcb

    def set_copper(self, choice: str):
        """Board copper for one run: "project" keeps [layout] as it is, "off" ideal wires,
        "traces" every routed signal net, "traces+power" those and the power nets."""
        choice = str(choice or "project").strip()
        if choice not in ("project", "off", "traces", "traces+power"):
            raise ValueError(f"layout: {choice!r}; choose project, off, traces or traces+power")
        if choice == "project":
            self.layout_override = None
        elif choice == "off":
            self.layout_override = {}
        else:
            if self.file("pcb") is None:
                raise ValueError(f"{self.path}: board copper needs the board's PCB file "
                                 "([board] pcb = ...)")
            base = {k: v for k, v in (self.config.get("layout") or {}).items()
                    if k not in ("nets", "power", "enabled")}
            self.layout_override = {**base, "nets": "all",
                                    "power": "all" if choice == "traces+power" else []}

    def pin_net(self, name: str) -> tuple[str, str, str] | None:
        """``(ref, pin, net)`` when ``name`` is a part's pin written ``REF.PIN`` (``J1.1``) and
        no net has that name; else None. Unnamed nets (``Net-(C1-Pad2)``) are reached this way."""
        pin_nets = getattr(self, "pin_nets", None) or {}
        if "." not in name or name in set(pin_nets.values()):
            return None
        ref, _, pin = name.rpartition(".")
        net = pin_nets.get((ref, pin))
        return (ref, pin, net) if net else None

    def pin_names(self) -> dict[str, str]:
        """``{"REF.PIN": node}`` for every connected pin of the last build."""
        nets = set(self.pin_nets.values())
        return {f"{r}.{p}": self.pin_node(r, p, n) for (r, p), n in self.pin_nets.items()
                if f"{r}.{p}" not in nets}

    def port_node(self, net: str) -> str:
        """The node a test port named ``net`` goes on. ``REF.PIN`` (``J1.1``) names the net on
        that pin, at the pin itself where the net's copper is modelled. A net whose copper is
        modelled has a node per pin: the connector's pin (a J / P / X / CN part) when there is
        one, else the node that keeps the bare net name. Any other name is used as it is."""
        import re

        pin = Project.pin_net(self, net)
        if pin is not None:
            return Project.pin_node(self, *pin)
        m = self.layout.models.get(net) if self.layout is not None else None
        if m is None:
            return net
        conn = [node for (ref, _p), node in sorted(m.pin_nodes.items())
                if re.match(r"(J|P|X|CN)\d", ref)]
        return conn[0] if len(conn) == 1 else net

    def pin_node(self, ref: str, pin: str, net: str) -> str:
        """The node of part ``ref``'s ``pin`` on ``net``: its own node where the net's copper is
        modelled (a link to another board attaches at this connector's pad), else the net."""
        rep = self.layout
        for models in ((rep.models, rep.power) if rep is not None else ()):
            if net in models:
                return models[net].pin_nodes.get((ref, pin), net)
        return net

    def copper_nets(self) -> set[str]:
        return set(self.layout.models) if self.layout is not None else set()

    def copper_nodes(self) -> dict[str, str]:
        """{net modelled as copper: its home node} after a build (empty without [layout])."""
        rep = self.layout
        if rep is None:
            return {}
        return {**{n: m.net for n, m in rep.models.items()},
                **{n: m.net for n, m in rep.power.items()}}

    def run(self, save_to=None, **kw):
        circuit = self.build()
        if self.setup is not None:
            self.setup(circuit)
        rcfg = self.config.get("run", {})
        stop = rcfg.get("stop", "auto")
        if stop == "auto" and self.bench is not None and self.bench.stop:
            stop = self.bench.stop
        stop = self.stop_auto if stop == "auto" else float(stop)
        record = rcfg.get("record", "all")
        from quirket.system import solver_options

        bench_opts = self.bench.run if self.bench is not None else {}
        opts = {**solver_options(rcfg), **bench_opts, **kw}
        env = self.bench.envelope if self.bench is not None else {}
        if env:  # a circuit envelope (harmonic balance on slow steps)
            if "f0" not in env:
                from quirket.bench import strongest_sine

                f0 = strongest_sine(self.bench.drive)
                if f0 is None:
                    raise ValueError(f"bench {self.bench.name!r}: an envelope needs f0, or a "
                                     f"sine drive to take it from")
                env = {**env, "f0": f0}
            from quirket.bench import check_envelope_drives

            env = {**env, "step": env.get("step", stop / 2000.0)}
            check_envelope_drives(self.bench.drive, env["f0"], env.get("harmonics", 7),
                                  env["step"], f"bench {self.bench.name!r}")
            keep = ("reltol", "abstol_v", "abstol_i", "settle_logic")
            result = circuit.run_envelope(stop, **env, **{k: opts[k] for k in keep if k in opts})
        else:
            result = circuit.run(stop, record=record, **opts)
        if save_to is not None:
            from quirket.results import save

            save(result, save_to, {"project": str(self.path), "netlist": self.netlist.source,
                                   "pcb": str(self.file("pcb") or "")})
        return circuit, result


def load(path) -> Project:
    p = Path(path)
    if p.is_dir():
        p = p / "quirket.toml"
    with open(p, "rb") as f:
        cfg = tomllib.load(f)
    if isinstance(cfg.get("board"), list):  # [[board]] tables: a system of boards (M7)
        from quirket.system import System

        return System(p.resolve(), cfg)
    return Project(p.resolve(), cfg)
