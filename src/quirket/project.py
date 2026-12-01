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

    [stimulus.U1]                            # firmware for an MCU block
    type = "uart_prbs"
    bytes = 4
    start = 20e-6

    [[fixture]]                              # one per connector channel
    type = "rs422_far_end"
    channel = 1
    tx = ["TX1_A", "TX1_B"]
    rx = ["RX1_A", "RX1_B"]
    cable_m = 10

    [run]
    stop = "auto"                            # or seconds
    record = "all"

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
from quirket.library import default_rules
from quirket.parts.ti import AM26C31, AM26C32

# ---------------------------------------------------------------------------------------------
# fixtures: what plugs into a connector


def rs422_far_end(board, ch: int, tx, rx, baud=115_200, cable_m=10.0, cable_model="lossless",
                  data=None, supply="VCC_FAR", idle=25e-6, termination=120.0, bias=1e3, **_):
    """Far board on one RS-422 channel: cable from our TX pair into a 120 ohm + 1 k biased
    AM26C32 and UART decoder; an AM26C31 + UART source driving a cable into our RX pair."""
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


FIXTURES = {"rs422_far_end": rs422_far_end}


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

    @property
    def root(self) -> Path:
        return self.path.parent

    def file(self, key: str) -> Path | None:
        b = self.config.get("board", {})
        return self.root / b[key] if key in b else None

    def read_netlist(self):
        src = self.file("kicad") or self.file("netlist")
        if src is None:
            raise ValueError(f"{self.path}: [board] needs kicad = ... or netlist = ...")
        return read_project(src) if src.suffix != ".net" else read_netlist(src)

    def build(self):
        cfg = self.config
        self.netlist = self.read_netlist()
        params = {ref: dict(p) for ref, p in cfg.get("params", {}).items()}
        start_end = 0.0
        for ref, st in cfg.get("stimulus", {}).items():
            if st.get("type") != "uart_prbs":
                raise ValueError(f"stimulus for {ref}: unknown type {st.get('type')!r}")
            n_bytes, start = int(st.get("bytes", 4)), float(st.get("start", 20e-6))
            channels = st.get("channels", list(range(1, 9)))
            self.data = {ch: prbs_bytes(n_bytes, seed=0x11 * ch) for ch in channels}
            params.setdefault(ref, {})["firmware"] = uart_prbs_firmware(self.data, start)
            self.baud = float(params[ref].get("baud", self.baud))
            start_end = max(start_end, start + (n_bytes * 10 + 4) / self.baud * 1.03)
        name = cfg.get("board", {}).get("name", self.root.name)
        circuit, self.rows = build_circuit(self.netlist, default_rules(params=params), name=name)
        for s in cfg.get("supply", []):
            circuit.add(VSource(s["name"], p=s["net"], n=s.get("ref", "GND"),
                                dc=float(s["volts"])))
        for fx in cfg.get("fixture", []):
            kw = dict(fx)
            kind = kw.pop("type")
            if kind not in FIXTURES:
                raise ValueError(f"unknown fixture type {kind!r}; known: {sorted(FIXTURES)}")
            ch = int(kw.pop("channel"))
            kw.setdefault("baud", self.baud)
            kw.setdefault("data", self.data.get(ch))
            FIXTURES[kind](circuit, ch, **kw)
        self.stop_auto = start_end + 20e-6
        circuit.data = self.data
        return circuit

    def run(self, save_to=None, **kw):
        circuit = self.build()
        rcfg = self.config.get("run", {})
        stop = rcfg.get("stop", "auto")
        stop = self.stop_auto if stop == "auto" else float(stop)
        record = rcfg.get("record", "all")
        result = circuit.run(stop, record=record, **kw)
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
        return Project(p.resolve(), tomllib.load(f))
