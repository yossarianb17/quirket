"""SPI (modes 0 to 3, any word size, MSB or LSB first) and QSPI (four data lines)."""

from __future__ import annotations

from typing import ClassVar

from quirket.core.digital import Transaction
from quirket.digital.protocols import Protocol, register


def _bits(data: bytes, msb_first: bool, width: int = 1):
    """Bit groups of ``width`` in shift order."""
    for byte in data:
        order = range(8 - width, -1, -width) if msb_first else range(0, 8, width)
        for k in order:
            yield (byte >> k) & ((1 << width) - 1)


def _pack(groups, msb_first: bool, width: int = 1) -> bytes:
    per = 8 // width
    out = bytearray()
    for i in range(0, len(groups) - len(groups) % per, per):
        byte = 0
        for j, g in enumerate(groups[i:i + per]):
            sh = 8 - width * (j + 1) if msb_first else width * j
            byte |= (int(g) & ((1 << width) - 1)) << sh
        out.append(byte)
    return bytes(out)


def _level(v):
    return v if v in (0, 1) else 0


@register
class SPI(Protocol):
    """Controller side: one transaction is one CS frame; MOSI carries ``data``, the bits read
    on MISO go to ``txn.meta["miso"]``. The monitor emits one transaction per CS frame (kind
    "frame", data the MOSI bytes, ``meta["miso"]`` the MISO bytes)."""

    name = "spi"
    outputs = ("SCK", "MOSI", "CS")
    inputs = ("MISO",)
    params: ClassVar[dict] = {
        "rate": (1e6, "Hz", "SCK frequency"),
        "mode": (0, "", "SPI mode 0..3 (CPOL = mode >> 1, CPHA = mode & 1)"),
        "msb_first": (True, "", "bit order"),
        "cs_active": (0, "", "CS level that selects the target"),
        "cs_setup": (None, "s", "CS active to the first edge (None: half a clock)"),
        "cs_hold": (None, "s", "last edge to CS inactive (None: half a clock)"),
    }
    idle: ClassVar[dict] = {"SCK": 0, "MOSI": 0, "CS": 1}
    width = 1
    data_roles = ("MOSI",)

    def idle_levels(self, s):
        return {**self.idle, "SCK": int(s["mode"]) >> 1, "CS": 1 - int(s["cs_active"])}

    def _idle_cs(self, s):
        return 1 - int(s["cs_active"])

    async def transmit(self, ctx, txn):
        s = ctx.settings()
        half = 0.5 / float(s["rate"])
        cpol, cpha = int(s["mode"]) >> 1, int(s["mode"]) & 1
        msb = bool(s["msb_first"])
        ctx.out("SCK", cpol)
        ctx.out("CS", int(s["cs_active"]))
        await ctx.delay(half if s["cs_setup"] is None else float(s["cs_setup"]))
        read = []
        for g in _bits(bytes(txn.data or b""), msb, self.width):
            if not cpha:
                self._put(ctx, g)
                await ctx.delay(half)
                ctx.out("SCK", 1 - cpol)  # leading edge: sample
                read.append(self._get(ctx))
                await ctx.delay(half)
                ctx.out("SCK", cpol)
            else:
                ctx.out("SCK", 1 - cpol)  # leading edge: shift
                self._put(ctx, g)
                await ctx.delay(half)
                ctx.out("SCK", cpol)  # trailing edge: sample
                read.append(self._get(ctx))
                await ctx.delay(half)
        await ctx.delay(half if s["cs_hold"] is None else float(s["cs_hold"]))
        ctx.out("CS", self._idle_cs(s))
        await ctx.delay(half)
        txn.meta["miso"] = _pack(read, msb, self.width)

    def _put(self, ctx, g):
        ctx.out("MOSI", g)

    def _get(self, ctx):
        return _level(ctx.read("MISO"))

    def duration(self, txn, s):
        n = len(txn.data or b"") * 8 // self.width
        return (n + 2) / float(s["rate"])

    def _sample_edge(self, s, level):
        cpol, cpha = int(s["mode"]) >> 1, int(s["mode"]) & 1
        leading = level == 1 - cpol
        return leading != bool(cpha)

    def _sample(self, ctx, state):
        state["mosi"].append(_level(ctx.read("MOSI")))
        state["miso"].append(_level(ctx.read("MISO")))

    def _frame(self, state, s, t0, t1):
        msb = bool(s["msb_first"])
        return Transaction("frame", _pack(state["mosi"], msb, self.width),
                           {"miso": _pack(state["miso"], msb, self.width)}, t_start=t0, t_end=t1)

    def on_edge(self, ctx, state, role, level, t):
        s = ctx.settings()
        if role == "CS":
            if level == int(s["cs_active"]):
                state.update(active=True, t0=t, mosi=[], miso=[])
            elif state.get("active"):
                state["active"] = False
                ctx.emit(self._frame(state, s, state["t0"], t))
        elif (role == "SCK" and state.get("active") and level in (0, 1)
              and self._sample_edge(s, level)):
            self._sample(ctx, state)


@register
class QSPI(SPI):
    """Quad SPI, all phases on four lines (IO0 is bit 0 of each nibble), mode 0 or 3, MSB
    nibble first. Write only: the transactor drives IO0..IO3; the monitor emits one "frame"
    per CS frame with the bytes it saw."""

    name = "qspi"
    outputs = ("SCK", "CS", "IO0", "IO1", "IO2", "IO3")
    inputs = ()
    idle: ClassVar[dict] = {"SCK": 0, "CS": 1, "IO0": 0, "IO1": 0, "IO2": 0, "IO3": 0}
    width = 4

    def _put(self, ctx, g):
        for k in range(4):
            ctx.out(f"IO{k}", (g >> k) & 1)

    def _get(self, ctx):
        return 0

    def _sample(self, ctx, state):
        state["mosi"].append(sum(_level(ctx.read(f"IO{k}")) << k for k in range(4)))
        state["miso"].append(0)

    def _frame(self, state, s, t0, t1):
        return Transaction("frame", _pack(state["mosi"], True, 4), {}, t_start=t0, t_end=t1)
