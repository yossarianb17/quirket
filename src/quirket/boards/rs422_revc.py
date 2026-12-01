"""rs422_uart rev C, imported from its KiCad netlist, with far-end test fixtures (M2).

``make_board()`` imports the netlist with the generic KiCad rules (``quirket.library``), adds the 5 V supply and, on each channel connector, a far-end fixture: a cable from
our TX pair to a far board's 120 ohm + 1 k bias termination and AM26C32 + UART decoder, and a
far AM26C31 + UART source driving a cable into our RX pair. The far board has its own supply
(V_FAR), so ``V5`` carries only this board's current.
"""

from __future__ import annotations

from pathlib import Path

from quirket.blocks import Capacitor, Resistor, VSource
from quirket.bridges import TwistedPair
from quirket.digital import UartRx, UartTx, prbs_bytes
from quirket.io.kicad import Rule, build_circuit, parse_value, read_netlist
from quirket.library import default_rules, tie_rail_inputs
from quirket.parts.microchip import ATmega2560
from quirket.parts.ti import AM26C31, AM26C32, am26c31_channels, am26c32_channels

REPO = Path(__file__).resolve().parents[3]
DEFAULT_NETLIST = REPO / "boards" / "rs422_uart_revC" / "rs422_uart_revC_RECONSTRUCTED.net"

ATMEGA_PIN_NUMBERS = {
    "VCC": "10", "GND": "11", "TXD0": "3", "RXD0": "2", "TXD1": "46", "RXD1": "45",
    "TXD2": "13", "RXD2": "12", "TXD3": "64", "RXD3": "63", "PK0": "89", "PK1": "88",
    "PK2": "87", "PK3": "86", "PK4": "85", "PK5": "84", "PK6": "83", "PK7": "82",
}


def _two_pin(cls):
    def make(comp, pins):
        return [cls(comp.ref, pins.get("1"), pins.get("2"), parse_value(comp.value))]

    return make


def revc_rules(mcu_params=None):
    """The hand-written M2 rules, kept as the reference the generic rules are tested against."""
    mcu_params = mcu_params or {}

    def mcu(comp, pins):
        kw = {name: pins.get(num) for name, num in ATMEGA_PIN_NUMBERS.items()}
        return [ATmega2560(comp.ref, **kw, **mcu_params)]

    def is_part(prefix):
        return lambda c: c.value.upper().startswith(prefix) or c.part.upper().startswith(prefix)

    def lib_part(part):
        return lambda c: c.lib == "Device" and c.part == part

    return [
        Rule("resistor", lib_part("R"), _two_pin(Resistor)),
        Rule("capacitor", lib_part("C"), _two_pin(Capacitor)),
        Rule("crystal", lib_part("Crystal"),
             lambda c, p: f"no analog model; sets U1 f_cpu = {c.value}"),
        Rule("ATmega2560", is_part("ATMEGA2560"), mcu),
        Rule("AM26C31", is_part("AM26C31"), lambda c, p: am26c31_channels(c.ref, p)),
        Rule("AM26C32", is_part("AM26C32"), lambda c, p: am26c32_channels(c.ref, p)),
        Rule("connector", lambda c: c.lib == "Connector",
             lambda c, p: "board edge; far-end fixture or supply attaches to its nets"),
    ]


def make_board(netlist=DEFAULT_NETLIST, n_bytes=4, baud=115_200, cable_m=10.0,
               far_end=True, firmware_tx=True, mcu_params=None, cable_model="lossless"):
    nl = read_netlist(netlist)
    mcu_params = dict(mcu_params or {})
    data = {ch: prbs_bytes(n_bytes, seed=0x11 * ch) for ch in range(1, 9)}

    async def firmware(mcu):
        if not firmware_tx:
            return
        await mcu.delay(20e-6)
        for ch, u in enumerate(mcu.channels(), start=1):
            u.write(data[ch])

    mcu_params.setdefault("firmware", firmware)
    mcu_params.setdefault("baud", baud)
    board, rows = build_circuit(nl, default_rules(params={"U1": mcu_params}),
                                name="rs422_uart_revC")
    board.add(VSource("V5", p="+5V", n="GND", dc=5.0))
    board.data = data
    if far_end:
        board.add(VSource("V_FAR", p="VCC_FAR", n="GND", dc=5.0))
        for ch in range(1, 9):
            add_far_end(board, ch, data[ch], baud, cable_m, cable_model)
    tie_rail_inputs(board, ("+5V", "GND"))  # AM26C31 G and G# are strapped on this netlist
    return board, rows, nl


def add_far_end(board, ch, data, baud, cable_m, cable_model):
    f = f"F{ch}"
    # our TX pair -> cable -> far receiver with rev C's 120 ohm + 1 k bias
    board.add(TwistedPair(f"W{ch}T", a1=f"TX{ch}_A", b1=f"TX{ch}_B", a2=f"{f}_RA", b2=f"{f}_RB",
                          length=cable_m, model=cable_model))
    board.add(Resistor(f"{f}RT", f"{f}_RA", f"{f}_RB", 120.0))
    board.add(Resistor(f"{f}RB1", "VCC_FAR", f"{f}_RA", 1e3))
    board.add(Resistor(f"{f}RB2", f"{f}_RB", "GND", 1e3))
    board.add(AM26C32(f"{f}U2", A=f"{f}_RA", B=f"{f}_RB", Y=f"{f}_RXD", VCC="VCC_FAR",
                      GND="GND"))
    board.add(UartRx(f"{f}RX", RXD=f"{f}_RXD", baud=baud))
    # far source -> far driver -> cable -> our RX pair
    board.add(UartTx(f"{f}TX", TXD=f"{f}_TXD", baud=baud, data=data, idle=25e-6))
    board.add(AM26C31(f"{f}U1", A=f"{f}_TXD", Y=f"{f}_TA", Z=f"{f}_TB", VCC="VCC_FAR",
                      GND="GND"))
    board.add(TwistedPair(f"W{ch}R", a1=f"{f}_TA", b1=f"{f}_TB", a2=f"RX{ch}_A",
                          b2=f"RX{ch}_B", length=cable_m, model=cable_model))
