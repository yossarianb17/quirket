"""One RS422 channel of rs422_uart rev C (M1 prototype).

UART source -> AM26C31 driver -> twisted pair -> 120 ohm termination with 1 k idle bias ->
AM26C32 receiver at 5 V -> UART decoder. Board facts from the project scope doc: 5 V,
120 ohm termination and 1 k bias (RXA to VCC, RXB to GND) on every RX pair.
"""

from __future__ import annotations

from quirket.blocks import Resistor, VSource
from quirket.bridges import TwistedPair
from quirket.core.circuit import Circuit
from quirket.digital import UartRx, UartTx, prbs_bytes
from quirket.parts.ti import AM26C31, AM26C32


def make_channel(length_m=10.0, baud=115_200, data=None, n_bytes=12, terminated=True,
                 cable_connected=True, cable_model="lossless", idle=None, **cable_kw) -> Circuit:
    data = prbs_bytes(n_bytes) if data is None else data
    board = Circuit("rs422_ch1")
    board.add(VSource("V1", p="VCC", n="GND", dc=5.0))
    board.add(UartTx("TX", TXD="TXD", baud=baud, data=data, idle=idle))
    board.add(AM26C31("U1", A="TXD", Y="TXA", Z="TXB", VCC="VCC", GND="GND"))
    if cable_connected:
        board.add(TwistedPair("W1", a1="TXA", b1="TXB", a2="RXA", b2="RXB", length=length_m,
                              model=cable_model, **cable_kw))
    if terminated:
        board.add(Resistor("RT", "RXA", "RXB", 120.0))
    board.add(Resistor("RB1", "VCC", "RXA", 1e3))
    board.add(Resistor("RB2", "RXB", "GND", 1e3))
    board.add(AM26C32("U2", A="RXA", B="RXB", Y="RXD", VCC="VCC", GND="GND"))
    board.add(UartRx("RX", RXD="RXD", baud=baud))
    return board


def frame_time(n_bytes: int, baud: float) -> float:
    return 10 * n_bytes / baud


def channel_board(c, length=10.0, baud=115_200, model="lossless", n_bytes=16):
    """The M1 channel (``make_channel``) as a Python board for a system (M7): its blocks are
    added to ``c``; no ports. ``stop_time`` gives the M1 stop for the same settings."""
    for blk in make_channel(length, baud, n_bytes=n_bytes, cable_model=model).blocks.values():
        blk._bound = {}
        c.add(blk)
    return {}


def stop_time(length, baud, n_bytes):
    """M1's stop: start bits, ``n_bytes`` 8N1 frames, 3 idle bits and three cable delays."""
    return (2 + 10 * n_bytes + 3) / baud + 3 * length * 5.05e-9
