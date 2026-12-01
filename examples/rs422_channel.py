"""One RS422 channel of rs422_uart rev C: run it, print the decoded bytes and the eye.

Usage: python examples/rs422_channel.py [length_m] [baud] [lossless|lossy]
"""

import sys

from quirket.boards.rs422 import make_channel
from quirket.digital import bit_errors


def main(length=10.0, baud=115_200, model="lossless"):
    board = make_channel(length, baud, data=b"Hello", cable_model=model)
    result = board.run(stop=(2 + 50 + 3) / baud + 3 * length * 5.05e-9)
    tx, rx = result.block("TX"), result.block("RX")
    eye = result.eye(result.v("RXA") - result.v("RXB"), bit=1 / baud, bits=tx.bits)
    print(f"received {bytes(rx.received)!r}, bit errors {bit_errors(tx.data, bytes(rx.received))}")
    print(f"eye height {eye.height:.3f} V, width at +/-200 mV {eye.width(0.4):.2f} UI")
    return result


if __name__ == "__main__":
    args = sys.argv[1:]
    main(float(args[0]) if args else 10.0, float(args[1]) if len(args) > 1 else 115_200,
         args[2] if len(args) > 2 else "lossless")
