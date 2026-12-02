"""A far-end RS-422 board as a board of its own (M7 stage A), for systems built from boards.

The same parts as the ``rs422_far_end`` fixture in :mod:`quirket.project` (120 ohm
termination, 1 k bias to its own supply and to ground, AM26C32 receiver, UART decoder; a UART
source driving an AM26C31), without the cable: in a system the cable is part of the link
between this board's J1 and the other board's connector.

J1 pinout (assumed, mirrors the rev C connectors so a pin-numbered link lines up):
1 = RX_A, 2 = RX_B (what the other board transmits), 3 = TX_A, 4 = TX_B, 5 = GND.
"""

from __future__ import annotations

from quirket.blocks import Resistor, VSource
from quirket.digital import UartRx, UartTx, prbs_bytes
from quirket.parts.ti import AM26C31, AM26C32


def far_end(c, channel: int = 1, n_bytes: int = 4, seed: int | None = None, baud=115_200,
            idle=25e-6, termination=120.0, bias=1e3, volts=5.0):
    """Build the board into circuit ``c`` with local names; return its ports.

    The UART source sends ``n_bytes`` PRBS bytes (seed ``0x11 * channel`` unless given, the same
    data the rev C project's ``uart_prbs`` stimulus uses for that channel)."""
    data = prbs_bytes(int(n_bytes), seed=int(seed) if seed is not None else 0x11 * int(channel))
    c.add(VSource("V", p="VCC", n="GND", dc=float(volts)))
    c.add(Resistor("RT", "RA", "RB", float(termination)))
    c.add(Resistor("RB1", "VCC", "RA", float(bias)))
    c.add(Resistor("RB2", "RB", "GND", float(bias)))
    c.add(AM26C32("U2", A="RA", B="RB", Y="RXD", VCC="VCC", GND="GND"))
    c.add(UartRx("RX", RXD="RXD", baud=baud))
    c.add(UartTx("TX", TXD="TXD", baud=baud, data=data, idle=idle))
    c.add(AM26C31("U1", A="TXD", Y="TA", Z="TB", VCC="VCC", GND="GND"))
    return {"J1": {"1": "RA", "2": "RB", "3": "TA", "4": "TB", "5": "GND"}}
