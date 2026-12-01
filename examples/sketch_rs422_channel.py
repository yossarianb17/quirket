"""M1 prototype as it should read once the API exists. DESIGN SKETCH: does not run yet.

Source of truth for the API: vault/Milestones/M0-setup/Baselines/Pin API sketch.md
"""

from quirket.digital import UartRx, UartTx
from quirket.parts.ti import AM26C31, AM26C32

from quirket import Circuit
from quirket.blocks import Resistor, VSource
from quirket.bridges import TwistedPair


def make_channel(length_m=10.0, baud=115_200, terminated=True):
    board = Circuit("rs422_ch1")
    board.add(VSource("V1", p="VCC", n="GND", dc=5.0))
    board.add(UartTx("TX", TXD="TXD", baud=baud, data=b"Hello"))
    board.add(AM26C31("U1", A="TXD", Y="TXA", Z="TXB", VCC="VCC", GND="GND"))
    board.add(TwistedPair("W1", a1="TXA", b1="TXB", a2="RXA", b2="RXB",
                          length=length_m, z0=120.0, delay_per_m=5.0e-9))
    if terminated:
        board.add(Resistor("RT", "RXA", "RXB", 120.0))
    board.add(Resistor("RB1", "VCC", "RXA", 1e3))
    board.add(Resistor("RB2", "RXB", "GND", 1e3))
    board.add(AM26C32("U2", A="RXA", B="RXB", Y="RXD", VCC="VCC", GND="GND"))
    board.add(UartRx("RX", RXD="RXD", baud=baud))
    return board


if __name__ == "__main__":
    result = make_channel().run(stop=1.2e-3)
    rx = result.v("RXA") - result.v("RXB")
    result.eye(rx, bit=1 / 115_200).plot()
    print(result.block("RX").received)
