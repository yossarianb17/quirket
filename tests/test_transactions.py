"""Transaction-level buses (``Bus`` pins): blocks exchange whole transfers instead of pin
levels, at no analog cost, and transactors turn them into pin activity where it matters.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Engine - digital scale.md."""

import time

import pytest

from quirket import Analog, Block, Bus, Circuit, Digital
from quirket.blocks import Capacitor, Resistor, VSource
from quirket.results import load, save


class Producer(Block):
    OUT = Bus()

    def __init__(self, name, n=4, period=1e-6, size=64, rate=1e9, **kw):
        super().__init__(name, **kw)
        self.n, self.period, self.size, self.rate = n, period, size, rate

    async def process(self):
        for k in range(self.n):
            data = bytes([k % 256]) * self.size
            self.OUT.send(data, kind="frame", duration=8 * self.size / self.rate, seq=k)
            await self.delay(self.period)


class Consumer(Block):
    IN = Bus()

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        self.got = []

    async def process(self):
        while True:
            txn = await self.IN.receive()
            self.got.append((self.now, txn.meta["seq"], len(txn.data)))


class Monitor(Block):
    IN = Bus()

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        self.seen = []

    @Block.on(IN)
    def _txn(self, txn, t):
        self.seen.append((t, txn.kind, txn.sender))


class SlowConsumer(Block):
    """Takes 3 us per transfer: transfers arriving meanwhile wait in its inbox, in order."""

    IN = Bus()

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        self.got = []

    async def process(self):
        while True:
            txn = await self.IN.receive()
            self.got.append(txn.meta["seq"])
            await self.delay(3e-6)


def test_a_transfer_arrives_after_its_duration_at_every_other_port():
    c = Circuit("tlm")
    c.add(Producer("P", OUT="eth", n=3, size=125, rate=1e9))  # 1 us on the wire each
    c.add(Consumer("C", IN="eth"))
    c.add(Monitor("M", IN="eth"))
    res = c.run(5e-6)
    got = c.blocks["C"].got
    assert [s for _, s, _ in got] == [0, 1, 2]
    assert [t for t, _, _ in got] == pytest.approx([1e-6, 2e-6, 3e-6], abs=1e-15)
    assert [k for _, k, _ in c.blocks["M"].seen] == ["frame"] * 3
    assert c.blocks["M"].seen[0][2] == "P.OUT"
    txns = res.transactions("eth")
    assert len(txns) == 3 and txns[1].t_start == pytest.approx(1e-6)
    assert txns[1].duration == pytest.approx(1e-6)


def test_the_sender_does_not_get_its_own_transfer_and_inboxes_keep_order():
    c = Circuit("tlm")
    c.add(Producer("P", OUT="bus", n=5, period=1e-6, size=1))
    c.add(SlowConsumer("S", IN="bus"))
    c.run(20e-6)
    assert c.blocks["S"].got == [0, 1, 2, 3, 4]
    assert not c.engine.kernel._inbox.get(("P", "OUT"))


def test_transfers_cost_the_analog_side_nothing():
    """A million-byte stream next to an RC: the analog step count does not grow with it."""

    def make(n):
        c = Circuit("tlm")
        c.add(VSource("V1", p="v", n="GND", dc=1.0))
        c.add(Resistor("R1", a="v", b="x", value=1e3))
        c.add(Capacitor("C1", a="x", b="GND", value=1e-9))
        c.add(Producer("P", OUT="b", n=n, period=1e-8, size=1000, rate=1e12))
        c.add(Consumer("C", IN="b"))
        return c

    quiet = make(1).run(1e-5)
    t0 = time.perf_counter()
    c = make(1000)
    busy = c.run(1e-5)
    assert time.perf_counter() - t0 < 10.0
    assert len(c.blocks["C"].got) == 1000
    assert busy.engine.stats["steps"] <= quiet.engine.stats["steps"] + 2


def test_a_bus_net_cannot_join_pin_level_nets():
    class Pinny(Block):
        A = Digital()

    c = Circuit("tlm")
    c.add(Consumer("C", IN="n1"))
    c.add(Pinny("X", A="n1"))
    with pytest.raises(ValueError, match="transactor"):
        c.run(1e-6)


class SpiTransactor(Block):
    """Example transactor: each byte transfer on IN is shifted out MSB first on SCK/MOSI."""

    IN = Bus()
    SCK = Digital(out=True)
    MOSI = Digital(out=True)

    async def process(self):
        self.SCK.set(0)
        while True:
            txn = await self.IN.receive()
            for byte in txn.data:
                for bit in range(7, -1, -1):
                    self.MOSI.set((byte >> bit) & 1)
                    await self.delay(50e-9)
                    self.SCK.set(1)
                    await self.delay(50e-9)
                    self.SCK.set(0)


class Driver(Block):
    A = Digital()
    Y = Analog()
    VCC = Analog()
    GND = Analog()

    def build(self, b):
        self.drv = b.driver(self.Y, self.VCC, self.GND, r_up=50.0, t_rise=1e-9)

    @Block.on(A)
    def _a(self, level, t):
        self.drv.set(level)


class Sender(Block):
    OUT = Bus()

    async def process(self):
        await self.delay(1e-7)
        self.OUT.send(bytes([0xA5]), kind="write")


def test_a_transactor_turns_a_transfer_into_pins_and_analog():
    c = Circuit("tlm")
    c.add(VSource("V1", p="vcc", n="GND", dc=3.3))
    c.add(Sender("S", OUT="spi_tx"))
    c.add(SpiTransactor("T", IN="spi_tx", SCK="sck", MOSI="mosi"))
    c.add(Driver("D", A="mosi", Y="mosi_a", VCC="vcc", GND="GND"))
    c.add(Resistor("R", a="mosi_a", b="GND", value=10e3))
    res = c.run(1.2e-6)
    sck = res.d("sck").edges(+1)
    assert len(sck) == 8
    bits = [res.d("mosi").at(t) for t in sck]
    assert bits == [1, 0, 1, 0, 0, 1, 0, 1]
    v = res.v("mosi_a")
    assert [int(v.at(t) > 1.65) for t in sck] == bits


def test_transfers_are_saved_with_the_run(tmp_path):
    c = Circuit("tlm")
    c.add(Producer("P", OUT="eth", n=2, size=4))
    c.add(Consumer("C", IN="eth"))
    res = c.run(3e-6)
    p = save(res, tmp_path / "r.qres")
    saved = load(p).transactions("eth")
    assert [x["data"] for x in saved] == [{"hex": "00000000"}, {"hex": "01010101"}]
    assert saved[1]["meta"] == {"seq": 1} and saved[1]["sender"] == "P.OUT"
