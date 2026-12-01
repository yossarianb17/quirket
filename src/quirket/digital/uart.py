"""UART bit source and decoder (8N1 by default), written as digital processes."""

from __future__ import annotations

from quirket.core.block import Block, Digital, Param


def uart_frame(byte: int, data_bits: int = 8, stop_bits: int = 1) -> list[int]:
    """Start bit, data bits LSB first, stop bit(s)."""
    return [0] + [(byte >> k) & 1 for k in range(data_bits)] + [1] * stop_bits


def prbs_bytes(n: int, seed: int = 0x5A) -> bytes:
    """n bytes from a PRBS-7 (x^7 + x^6 + 1) bit stream: rich in run lengths, reproducible."""
    state = seed & 0x7F or 1
    out = bytearray()
    for _ in range(n):
        byte = 0
        for k in range(8):
            bit = ((state >> 6) ^ (state >> 5)) & 1
            state = ((state << 1) | bit) & 0x7F
            byte |= bit << k
        out.append(byte)
    return bytes(out)


def bit_errors(sent: bytes, received: bytes) -> tuple[int, int]:
    """(bit errors, bits compared); a missing byte counts as 8 errors."""
    errs = 0
    for k, s in enumerate(sent):
        if k < len(received):
            errs += (s ^ received[k]).bit_count()
        else:
            errs += 8
    errs += 8 * max(0, len(received) - len(sent))
    return errs, 8 * len(sent)


class UartTx(Block):
    """Sends ``data`` once, back-to-back 8N1 frames after ``idle`` seconds of idle-high line."""

    TXD = Digital(out=True)

    baud = Param(115_200, "bit/s", "baud rate")
    data = Param(b"Hello", "", "bytes to send")
    idle = Param(None, "s", "idle time before the first frame (None: 2 bit times)")
    gap = Param(0.0, "s", "idle time between frames")

    async def process(self):
        self.bits: list[tuple[float, int]] = []  # (start time, bit) per unit interval
        ui = 1.0 / self.baud
        self.TXD.set(1)
        await self.delay(self.idle if self.idle is not None else 2 * ui)
        for byte in self.data:
            for bit in uart_frame(byte):
                self.bits.append((self.now, bit))
                self.TXD.set(bit)
                await self.delay(ui)
            if self.gap:
                await self.delay(self.gap)
        self.done_at = self.now


class UartRx(Block):
    """Decodes 8N1 frames: falling edge, check start at mid-bit, sample each bit centre."""

    RXD = Digital()

    baud = Param(115_200, "bit/s", "baud rate")

    async def process(self):
        self.received = bytearray()
        self.framing_errors = 0
        self.sample_times: list[float] = []
        ui = 1.0 / self.baud
        while True:
            await self.edge(self.RXD, 0)
            await self.delay(ui / 2)
            if self.RXD.value != 0:
                continue  # glitch, not a start bit
            byte = 0
            for k in range(8):
                await self.delay(ui)
                self.sample_times.append(self.now)
                if self.RXD.value == 1:
                    byte |= 1 << k
            await self.delay(ui)
            if self.RXD.value != 1:
                self.framing_errors += 1
            self.received.append(byte)
            # resynchronise on the next falling edge (we are mid stop bit)
