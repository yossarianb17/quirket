"""UART: asynchronous serial, LSB first, start bit, optional parity, stop bits."""

from __future__ import annotations

from typing import ClassVar

from quirket.core.digital import Transaction
from quirket.digital.protocols import Protocol, register


@register
class UART(Protocol):
    """One transaction is a run of bytes on TX; the monitor emits one per byte (kind "byte",
    ``meta`` parity_ok, framing_ok), sampling each bit at its centre from the start edge."""

    name = "uart"
    outputs = ("TX",)
    params: ClassVar[dict] = {
        "baud": (115_200, "bit/s", "baud rate"),
        "data_bits": (8, "", "data bits per character"),
        "parity": ("none", "", "'none', 'even' or 'odd'"),
        "stop_bits": (1, "", "stop bits"),
        "idle_bits": (2, "", "idle bit times before each transaction"),
    }
    idle: ClassVar[dict] = {"TX": 1}

    @staticmethod
    def frame(byte, s) -> list[int]:
        n = int(s["data_bits"])
        bits = [(byte >> k) & 1 for k in range(n)]
        par = []
        if s["parity"] in ("even", "odd"):
            par = [(sum(bits) + (s["parity"] == "odd")) & 1]
        return [0, *bits, *par] + [1] * int(s["stop_bits"])

    async def transmit(self, ctx, txn):
        s = ctx.settings()
        ui = 1.0 / float(s["baud"])
        ctx.out("TX", 1)
        await ctx.delay(int(s["idle_bits"]) * ui)
        for byte in bytes(txn.data or b""):
            for bit in self.frame(byte, s):
                ctx.out("TX", bit)
                await ctx.delay(ui)

    def duration(self, txn, s):
        n = 1 + int(s["data_bits"]) + (s["parity"] != "none") + int(s["stop_bits"])
        return (int(s["idle_bits"]) + n * len(txn.data or b"")) / float(s["baud"])

    def on_edge(self, ctx, state, role, level, t):
        if level != 0 or state.get("busy"):
            return
        s = ctx.settings()
        ui = 1.0 / float(s["baud"])
        state["busy"] = True
        n = int(s["data_bits"])
        has_par = s["parity"] in ("even", "odd")
        bits: list = []

        def sample():
            bits.append(ctx.read("TX"))
            if len(bits) == 1 and bits[0] != 0:  # a glitch, not a start bit
                state["busy"] = False
                return
            if len(bits) < 1 + n + has_par + 1:
                ctx.after(ui, sample)
                return
            data = bits[1:1 + n]
            byte = sum((b == 1) << k for k, b in enumerate(data))
            ok_par = True
            if has_par:
                ok_par = (sum(b == 1 for b in data) + (bits[1 + n] == 1)
                          + (s["parity"] == "odd")) % 2 == 0
            state["busy"] = False
            ctx.emit(Transaction("byte", bytes([byte]), {"parity_ok": ok_par,
                                 "framing_ok": bits[-1] == 1}, t_start=t, t_end=ctx.now))

        ctx.after(ui / 2, sample)
