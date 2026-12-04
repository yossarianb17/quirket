"""Transaction-level memory: a RAM or flash as one ``Bus`` port with access timing.

Requests on ``PORT``: kind "write" (``meta["addr"]``, ``data`` bytes) and kind "read"
(``meta["addr"]``, ``meta["length"]``). Each is served in arrival order, one at a time: a
write is answered "write_done" and a read "read_data" (``data`` the bytes) after ``latency`` +
bytes / ``bandwidth`` (+ ``t_write_extra`` per write, e.g. a flash program time). An access
outside ``size`` is answered "error". ``.busy_time`` adds up the time spent serving, so a test
can read the load a recording stream puts on the memory. Pin-level interfaces (SPI flash,
DDR) put a transactor from :mod:`quirket.digital.protocols` in front of it.
"""

from __future__ import annotations

from collections import deque

from quirket.core.block import Block, Bus, Param


class Memory(Block):
    category = "ic"
    PORT = Bus()

    size = Param(1 << 20, "byte", "capacity")
    latency = Param(50e-9, "s", "first-access time")
    bandwidth = Param(400e6, "byte/s", "transfer rate after the first access")
    t_write_extra = Param(0.0, "s", "extra time per write (program time)")
    fill = Param(0xFF, "", "contents at power-up (erased flash 0xFF)")

    def build(self, b):
        self.data = bytearray([int(self.fill) & 0xFF]) * int(self.size)
        self.busy_time = 0.0
        self.log: list[tuple[float, str, int, int]] = []  # (t, kind, addr, length)

    async def process(self):
        q: deque = deque()
        while True:
            txn = await self.PORT.receive()
            q.append(txn)
            while q:
                req = q.popleft()
                addr = int(req.meta.get("addr", 0))
                if req.kind == "write":
                    payload = bytes(req.data or b"")
                    n = len(payload)
                elif req.kind == "read":
                    n = int(req.meta.get("length", 0))
                else:
                    continue
                dt = float(self.latency) + n / float(self.bandwidth)
                if req.kind == "write":
                    dt += float(self.t_write_extra)
                self.busy_time += dt
                self.log.append((self.now, req.kind, addr, n))
                if addr < 0 or addr + n > len(self.data):
                    self.PORT.send(None, kind="error", duration=dt, addr=addr, length=n)
                    await self.delay(dt)
                    continue
                if req.kind == "write":
                    self.data[addr:addr + n] = payload
                    self.PORT.send(None, kind="write_done", duration=dt, addr=addr, length=n)
                else:
                    self.PORT.send(bytes(self.data[addr:addr + n]), kind="read_data",
                                   duration=dt, addr=addr, length=n)
                await self.delay(dt)
