"""Ethernet frames over RGMII (the MAC-to-PHY interface of gigabit PHYs).

A transaction of kind "frame" holds a MAC frame from the destination address to the end of
the payload; the transmitter pads it to 60 bytes, adds the preamble, SFD and FCS (CRC-32), and
sends it on TXD[3:0] / TX_CTL with TXC. At 1000 Mb/s (125 MHz) bits 3:0 go on the rising edge
and 7:4 on the falling edge; at 100 and 10 Mb/s (25 and 2.5 MHz) each nibble takes a whole
clock, low nibble first. Data change a quarter period before each edge (centre-aligned, as
an RGMII-ID PHY sees it). TXC runs only around frames (``idle_cycles`` before and after): a
continuous clock between frames would cost events and changes nothing a receiver decodes.
The monitor samples on both TXC edges, strips the preamble and SFD and checks the FCS
(``meta["fcs_ok"]``). Not modelled: TX_ER, in-band status, the 2 ns clock skew options."""

from __future__ import annotations

import zlib
from typing import ClassVar

from quirket.core.digital import Transaction
from quirket.digital.protocols import Protocol, register

PREAMBLE = bytes([0x55] * 7 + [0xD5])


def fcs(frame: bytes) -> bytes:
    """The Ethernet FCS of ``frame`` (CRC-32, sent least significant byte first)."""
    return (zlib.crc32(frame) & 0xFFFFFFFF).to_bytes(4, "little")


def wire_bytes(frame: bytes) -> bytes:
    """Preamble, SFD, the frame padded to 60 bytes, FCS: what goes on the wire."""
    frame = bytes(frame) + bytes(max(0, 60 - len(frame)))
    return PREAMBLE + frame + fcs(frame)


def mac_frame(dst: bytes, src: bytes, ethertype: int, payload: bytes) -> bytes:
    return bytes(dst) + bytes(src) + ethertype.to_bytes(2, "big") + bytes(payload)


@register
class RGMII(Protocol):
    name = "rgmii"
    outputs = ("TXC", "TX_CTL", "TXD0", "TXD1", "TXD2", "TXD3")
    params: ClassVar[dict] = {
        "speed": (1000, "Mb/s", "1000, 100 or 10"),
        "idle_cycles": (4, "", "clock cycles before and after each frame"),
        "ifg": (12, "byte", "inter-frame gap after each frame"),
    }
    idle: ClassVar[dict] = {"TXC": 0, "TX_CTL": 0, "TXD0": 0, "TXD1": 0, "TXD2": 0, "TXD3": 0}

    @staticmethod
    def period(s) -> float:
        return {1000: 8e-9, 100: 40e-9, 10: 400e-9}[int(s["speed"])]

    def _nib(self, ctx, n, en):
        ctx.out("TX_CTL", en)
        for k in range(4):
            ctx.out(f"TXD{k}", (n >> k) & 1)

    async def transmit(self, ctx, txn):
        s = ctx.settings()
        T = self.period(s)
        q = T / 4
        ddr = int(s["speed"]) == 1000
        data = bytes(txn.data or b"")
        if not txn.meta.get("raw"):
            data = wire_bytes(data)
        half_cycles = []  # (nibble, en) per half clock
        for _ in range(int(s["idle_cycles"])):
            half_cycles += [(0, 0), (0, 0)]
        for b in data:
            if ddr:
                half_cycles += [(b & 0xF, 1), (b >> 4, 1)]
            else:
                half_cycles += [(b & 0xF, 1), (b & 0xF, 1), (b >> 4, 1), (b >> 4, 1)]
        for _ in range(int(s["idle_cycles"])):
            half_cycles += [(0, 0), (0, 0)]
        clk = 0
        for nib, en in half_cycles:
            self._nib(ctx, nib, en)
            await ctx.delay(q)
            clk ^= 1
            ctx.out("TXC", clk)
            await ctx.delay(q)
        ctx.out("TXC", 0)
        await ctx.delay(int(s["ifg"]) * (T if ddr else 2 * T))

    def duration(self, txn, s):
        T = self.period(s)
        n = len(wire_bytes(bytes(txn.data or b"")))
        per = T if int(s["speed"]) == 1000 else 2 * T
        return (n + int(s["ifg"])) * per + 2 * int(s["idle_cycles"]) * T

    def on_edge(self, ctx, state, role, level, t):
        if role != "TXC" or level not in (0, 1):
            return
        s = ctx.settings()
        ddr = int(s["speed"]) == 1000
        en = ctx.read("TX_CTL") == 1
        nib = sum((ctx.read(f"TXD{k}") == 1) << k for k in range(4))
        if en:
            if not state.get("on"):
                state.update(on=True, t0=t, nibs=[])
            if ddr or level == 1:  # 10/100: one nibble per clock, on the rising edge
                state["nibs"].append(nib)
        elif state.get("on"):
            state["on"] = False
            nibs = state["nibs"]
            raw = bytes(nibs[i] | (nibs[i + 1] << 4) for i in range(0, len(nibs) - 1, 2))
            k = raw.find(b"\xd5")
            body = raw[k + 1:] if k >= 0 and set(raw[:k]) <= {0x55} else raw
            frame, crc = body[:-4], body[-4:]
            ok = len(body) >= 4 and fcs(frame) == crc
            ctx.emit(Transaction("frame", frame, {"fcs_ok": ok, "preamble_ok": k == 7},
                                 t_start=state["t0"], t_end=t))
