"""I2C bus on open-drain digital pins: a controller and a target, for any block.

Both sides only pull a line low (level 0) or let it go (``'Z'``); the pull-up resistors on the
board make the high level (``bridge_pull_resistors`` turns them into weak ``'H'`` drivers), so a
bus with no pull-up stays ``'Z'`` and the controller stops with an error. Timing follows the
I2C-bus specification (NXP UM10204): data changes while SCL is low, START is SDA falling while
SCL is high, STOP is SDA rising while SCL is high, the receiver pulls SDA low in the ninth clock
to acknowledge. The controller honours clock stretching (it waits for SCL to read high).

Use from a block::

    self.i2c = I2CController(self, self.SCL, self.SDA, rate=100e3)   # in process()
    await self.i2c.write(0x60, bytes([3, 0xFF]))

    I2CTarget(self, self.SCL, self.SDA, address=0x60, on_write=..., on_read=...).start()

Every transaction is logged in ``.log`` as :class:`Transfer` records.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from quirket.core.block import Block, Digital, Param


class I2CError(RuntimeError):
    pass


@dataclass
class Transfer:
    """One addressed transfer between START (or repeated START) and the next START or STOP."""

    t_start: float
    address: int
    read: bool
    data: bytearray = field(default_factory=bytearray)
    acked: list = field(default_factory=list)  # ACK (True) / NACK per byte, address first
    t_end: float | None = None

    @property
    def ok(self) -> bool:
        """Address and every written byte acknowledged (a read's last byte is NACKed on purpose)."""
        return all(self.acked[: len(self.acked) - (1 if self.read else 0)] or [False])


def _high(level) -> bool:
    return level == 1


class I2CController:
    """Bus controller (master) on ``scl`` / ``sda`` pins of ``owner``, at ``rate`` (Hz).

    The bit period is split in four quarters: data changes a quarter period after SCL falls,
    SCL is released at half period and pulled low again at the end. Methods are coroutines.
    """

    def __init__(self, owner, scl, sda, rate: float = 100e3):
        self.owner, self.scl, self.sda = owner, scl, sda
        self.rate = float(rate)
        self.log: list[Transfer] = []
        self._busy = False

    @property
    def period(self) -> float:
        return 1.0 / self.rate

    async def _release_scl(self):
        self.scl.set("Z")
        await self.owner.delay(0.0)
        level = self.scl.value
        if level == "Z":  # give the pull-ups a quarter period to appear (start of a run)
            await self.owner.delay(self.period / 4)
            level = self.scl.value
        if level == "Z":
            raise I2CError(f"{self.owner.name}: SCL ({self.scl.net}) has no pull-up")
        if not _high(level):  # clock stretching (or a stuck bus)
            await self.owner.edge(self.scl, 1)

    async def start(self):
        q = self.period / 4
        if self._busy:  # repeated START: SDA high while SCL low, then SCL high
            self.sda.set("Z")
            await self.owner.delay(q)
            await self._release_scl()
            await self.owner.delay(q)
        else:
            self.sda.set("Z")
            await self._release_scl()
            if self.sda.value == "Z":
                raise I2CError(f"{self.owner.name}: SDA ({self.sda.net}) has no pull-up")
            await self.owner.delay(q)
        self.sda.set(0)
        await self.owner.delay(2 * q)
        self.scl.set(0)
        self._busy = True

    async def stop(self):
        q = self.period / 4
        await self.owner.delay(q)
        self.sda.set(0)
        await self.owner.delay(q)
        await self._release_scl()
        await self.owner.delay(q)
        self.sda.set("Z")
        await self.owner.delay(2 * q)  # bus free time
        self._busy = False
        if self.log and self.log[-1].t_end is None:
            self.log[-1].t_end = self.owner.now

    async def _clock(self, level) -> int:
        """One bit: put ``level`` on SDA (``'Z'`` to read), clock it, return SDA mid-high."""
        q = self.period / 4
        await self.owner.delay(q)
        self.sda.set(level)
        await self.owner.delay(q)
        await self._release_scl()
        await self.owner.delay(q)
        bit = 1 if _high(self.sda.value) else 0
        await self.owner.delay(q)
        self.scl.set(0)
        return bit

    async def send_byte(self, byte: int) -> bool:
        for k in range(7, -1, -1):
            await self._clock("Z" if (byte >> k) & 1 else 0)
        return await self._clock("Z") == 0  # ACK

    async def recv_byte(self, ack: bool) -> int:
        byte = 0
        for _ in range(8):
            byte = (byte << 1) | await self._clock("Z")
        await self._clock(0 if ack else "Z")
        return byte

    async def write(self, address: int, data: bytes, stop: bool = True) -> Transfer:
        """START, address + W, ``data``; stops at the first NACK. Returns the transfer."""
        if self.log and self.log[-1].t_end is None:
            self.log[-1].t_end = self.owner.now
        await self.start()
        tr = Transfer(self.owner.now, address, False)
        self.log.append(tr)
        tr.acked.append(await self.send_byte((address << 1) & 0xFE))
        if tr.acked[0]:
            for b in data:
                ok = await self.send_byte(b)
                tr.data.append(b)
                tr.acked.append(ok)
                if not ok:
                    break
        if stop or not all(tr.acked):
            await self.stop()
        return tr

    async def read(self, address: int, n: int, stop: bool = True) -> Transfer:
        """(Repeated) START, address + R, ``n`` bytes (ACK all but the last)."""
        if self.log and self.log[-1].t_end is None:
            self.log[-1].t_end = self.owner.now
        await self.start()
        tr = Transfer(self.owner.now, address, True)
        self.log.append(tr)
        tr.acked.append(await self.send_byte(((address << 1) | 1) & 0xFF))
        if tr.acked[0]:
            for k in range(n):
                tr.data.append(await self.recv_byte(ack=k < n - 1))
                tr.acked.append(k < n - 1)
        if stop or not tr.acked[0]:
            await self.stop()
        return tr

    async def write_read(self, address: int, data: bytes, n: int) -> Transfer:
        """Write ``data`` (a register pointer), repeated START, read ``n`` bytes."""
        w = await self.write(address, data, stop=False)
        if not all(w.acked):
            return w
        return await self.read(address, n)


class I2CTarget:
    """Bus target (slave) at 7-bit ``address`` on ``scl`` / ``sda`` pins of ``owner``.

    ``on_write(byte, index, t)`` gets each byte written after the address (``index`` counts
    from 0 in the transfer) and returns whether to ACK; ``on_read(index, t)`` returns the next
    byte to send; ``on_stop(t)`` runs at STOP; ``on_address(read, t)`` returns whether to ACK
    the address (a part busy with an internal write cycle NACKs it). Edges are taken from the resolved net levels, so
    any controller (a block, a bench pattern) works.
    """

    def __init__(self, owner, scl, sda, address: int, on_write=None, on_read=None, on_stop=None,
                 on_address=None):
        self.owner, self.scl, self.sda = owner, scl, sda
        self.address = int(address)
        self.on_write = on_write or (lambda byte, index, t: True)
        self.on_read = on_read or (lambda index, t: 0xFF)
        self.on_stop = on_stop or (lambda t: None)
        self.on_address = on_address or (lambda read, t: True)
        self.log: list[Transfer] = []
        self._state = "idle"  # idle | addr | write | read | wait
        self._bit = 0
        self._shift = 0
        self._index = 0
        self._next = "idle"
        self._out = 0
        self._driving = False
        self._sda_level = "Z"
        self._scl_level = "Z"

    def start(self):
        """Listen to the bus (call from the owner's ``process``)."""
        if not (self.scl.connected and self.sda.connected):
            return
        k = self.owner._kernel
        self._scl_level, self._sda_level = k.level(self.scl.net), k.level(self.sda.net)
        k.listen(self.scl.net, self._on_scl)
        k.listen(self.sda.net, self._on_sda)

    def _drive(self, low: bool):
        if low != self._driving:
            self.sda.set(0 if low else "Z")
            self._driving = low

    # bus events -------------------------------------------------------------------------------
    def _on_sda(self, level, t):
        old, self._sda_level = self._sda_level, level
        if not _high(self._scl_level) or self._driving:
            return
        if _high(old) and level == 0:  # START (or repeated START)
            self._close(t)
            self._state, self._bit, self._shift = "addr", 0, 0
        elif old == 0 and _high(level):  # STOP
            self._close(t)
            if self._state != "idle":
                self._state = "idle"
                self.on_stop(t)

    def _close(self, t):
        if self.log and self.log[-1].t_end is None:
            self.log[-1].t_end = t

    def _on_scl(self, level, t):
        self._scl_level = level
        if self._state in ("idle", "wait"):
            return
        if _high(level):
            if self._bit < 8:
                if self._state in ("addr", "write"):
                    self._shift = ((self._shift << 1) | (1 if _high(self._sda_level) else 0)) & 0xFF
                self._bit += 1
            elif self._bit == 8:  # ninth clock high
                if self._state == "read":
                    ack = self._sda_level == 0
                    self.log[-1].acked.append(ack)
                    self._next = "read" if ack else "wait"
                self._bit = 9
            return
        # SCL fell
        if self._bit == 8 and self._state in ("addr", "write"):
            byte = self._shift
            if self._state == "addr":
                if byte >> 1 != self.address:
                    self._state = "idle"
                    return
                read = bool(byte & 1)
                if not self.on_address(read, t):
                    self.log.append(Transfer(t, self.address, read, acked=[False]))
                    self._state = "idle"
                    return
                self.log.append(Transfer(t, self.address, read, acked=[True]))
                self._index = 0
                self._next = "read" if read else "write"
                self._drive(True)
            else:
                ok = bool(self.on_write(byte, self._index, t))
                self.log[-1].data.append(byte)
                self.log[-1].acked.append(ok)
                self._index += 1
                self._next = "write" if ok else "wait"
                self._drive(ok)
        elif self._bit == 8 and self._state == "read":
            self._drive(False)  # release SDA for the controller's ACK
        elif self._bit == 9:
            self._drive(False)
            self._bit, self._shift = 0, 0
            prev, self._state = self._state, self._next
            if self._state == "read":
                self._out = int(self.on_read(self._index, t)) & 0xFF
                self.log[-1].data.append(self._out)
                self._index += 1
                self._drive(not (self._out >> 7) & 1)
            del prev
        elif self._state == "read" and 0 < self._bit < 8:
            self._drive(not (self._out >> (7 - self._bit)) & 1)


# a scripted controller for test benches ------------------------------------------------------
def parse_script(script) -> list[tuple]:
    """Steps of an I2C bench script: ``"38: 03 7F; 50: 00 10 / 4; wait 5e-3; 62 / 5"``.

    Each step (``;``-separated text, or a list of them) is ``ADDR: BYTES`` (write the hex
    bytes to the 7-bit hex address), ``ADDR: BYTES / N`` (write, repeated START, read N
    bytes), ``ADDR / N`` (read N bytes) or ``wait SECONDS``. Returns ``("w", addr, bytes)``,
    ``("wr", addr, bytes, n)``, ``("r", addr, n)`` and ``("wait", s)`` tuples."""
    items = script if isinstance(script, list) else str(script).split(";")
    out = []
    for raw in items:
        s = str(raw).strip()
        if not s:
            continue
        if s.lower().startswith("wait"):
            out.append(("wait", float(s[4:])))
            continue
        head, _, rest = s.partition(":") if ":" in s else (s.split("/")[0], "", "/" +
                                                            s.partition("/")[2])
        try:
            addr = int(head.strip(), 16)
            data, _, n = rest.partition("/")
            data = bytes.fromhex(data.strip())
            n = int(n) if n.strip() else None
        except ValueError:
            raise ValueError(f"I2C step {s!r}: give ADDR: BYTES, ADDR: BYTES / N, ADDR / N or "
                             "wait SECONDS (hex address and bytes)") from None
        if not 0 <= addr < 0x80:
            raise ValueError(f"I2C step {s!r}: a 7-bit address is 00-7F")
        if n is None:
            out.append(("w", addr, data))
        elif data:
            out.append(("wr", addr, data, n))
        else:
            out.append(("r", addr, n))
    return out


class I2CScript(Block):
    """A bench's I2C controller: runs a script of transfers (:func:`parse_script`) on the SCL
    and SDA nets from ``delay``, at ``rate``, with open-drain pins (the board's pull-ups make
    the high level). Every transfer is in ``.log``; an error (no pull-up) is in ``.error``."""

    category = "connector"

    SCL = Digital(open_drain=True)
    SDA = Digital(open_drain=True)
    script = Param("", "", "the transfers, e.g. \"38: 03 7F; 50: 00 10 / 4\"")
    rate = Param(100e3, "Hz", "SCL rate")
    start_at = Param(10e-6, "s", "time of the first START")

    async def process(self):
        self.log: list[Transfer] = []
        self.error = ""
        steps = parse_script(self.script)
        self.SCL.set("Z")
        self.SDA.set("Z")
        bus = I2CController(self, self.SCL, self.SDA, rate=float(self.rate))
        self.log = bus.log
        await self.delay(float(self.start_at))
        try:
            for st in steps:
                if st[0] == "wait":
                    await self.delay(st[1])
                elif st[0] == "w":
                    await bus.write(st[1], st[2])
                elif st[0] == "wr":
                    await bus.write_read(st[1], st[2], st[3])
                else:
                    await bus.read(st[1], st[2])
        except I2CError as e:
            self.error = str(e)
