"""Protocol registry (quirket.digital.protocols): transactors put transactions on pins, monitors
and the post-run decoder read them back, for every built-in protocol and setting tried.
References: the existing validated UART receiver, the CRC-32 check value, round trips.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Digital - protocols.md."""

from typing import ClassVar

import pytest

from quirket import Block, Bus, Circuit, Digital
from quirket.core.digital import Transaction
from quirket.digital import UartRx
from quirket.digital import protocols as P
from quirket.digital.protocols.ethernet import fcs, mac_frame, wire_bytes


class Host(Block):
    """A transaction-level source: sends each item of ``items`` on OUT, ``dt`` apart."""

    OUT = Bus()

    def __init__(self, name, items=(), dt=1e-6, kind="", **kw):
        super().__init__(name, **kw)
        self.items, self.dt, self.kind = items, dt, kind

    async def process(self):
        for x in self.items:
            await self.delay(self.dt)
            self.OUT.send(x, kind=self.kind)


class Sink(Block):
    IN = Bus()

    def __init__(self, name, **kw):
        super().__init__(name, **kw)
        self.got = []

    @Block.on(IN)
    def _in(self, txn, t):
        self.got.append(txn)


class High(Block):
    Y = Digital(out=True)

    async def process(self):
        self.Y.set(1)


def _loop(proto, items, stop, nets, dt=1e-6, kind="", **settings):
    c = Circuit(proto)
    c.add(Host("H", OUT="tx_bus", items=items, dt=dt, kind=kind))
    c.add(P.transactor(proto)("T", IN="tx_bus", **nets, **settings))
    c.add(P.monitor(proto)("M", OUT="rx_bus", **nets, **settings))
    c.add(Sink("S", IN="rx_bus"))
    res = c.run(stop)
    return c, res


SPI_NETS = {"SCK": "sck", "MOSI": "mosi", "CS": "cs", "MISO": "miso"}


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
@pytest.mark.parametrize("msb_first", [True, False])
def test_spi_round_trip_every_mode(mode, msb_first):
    items = [bytes([0x9F, 0x00, 0x5A]), bytes([0x03, 0xA5])]
    c, res = _loop("spi", items, 20e-6, SPI_NETS, dt=5e-6, rate=10e6, mode=mode,
                   msb_first=msb_first)
    got = [t.data for t in c.blocks["S"].got]
    assert got == items
    nets = {r: res.d(n) for r, n in SPI_NETS.items() if r != "MISO"}
    dec = P.decode("spi", nets, mode=mode, msb_first=msb_first)
    assert [t.data for t in dec] == items
    # SCK idles at CPOL
    assert res.d("sck").events[0][1] == mode >> 1


def test_spi_reads_miso():
    c = Circuit("spi")
    c.add(Host("H", OUT="b", items=[bytes([1, 2])]))
    c.add(P.transactor("spi")("T", IN="b", **SPI_NETS))
    c.add(High("HI", Y="miso"))
    c.add(P.monitor("spi")("M", **SPI_NETS))
    c.run(30e-6)
    assert c.blocks["T"].sent[0].meta["miso"] == b"\xff\xff"
    assert c.blocks["M"].decoded[0].meta["miso"] == b"\xff\xff"


def test_spi_frame_timing_follows_the_rate():
    _, res = _loop("spi", [bytes([0xFF])], 10e-6, SPI_NETS, rate=1e6)
    rises = res.d("sck").edges(+1)
    assert len(rises) == 8
    assert rises[1] - rises[0] == pytest.approx(1e-6)


def test_qspi_round_trip():
    nets = {"SCK": "sck", "CS": "cs", **{f"IO{k}": f"io{k}" for k in range(4)}}
    items = [bytes([0xEB, 0x12, 0x34, 0x56, 0xF0])]
    c, res = _loop("qspi", items, 10e-6, nets, rate=10e6)
    assert [t.data for t in c.blocks["S"].got] == items
    assert len(res.d("sck").edges(+1)) == 10  # two nibbles per byte


@pytest.mark.parametrize(("parity", "bits"), [("none", 8), ("even", 8), ("odd", 7)])
def test_uart_round_trip(parity, bits):
    data = bytes([0x48, 0x65, 0x00, 0x7F])
    c, res = _loop("uart", [data], 1e-3, {"TX": "tx"}, baud=115200, parity=parity,
                   data_bits=bits)
    got = c.blocks["S"].got
    assert b"".join(t.data for t in got) == data
    assert all(t.meta["parity_ok"] and t.meta["framing_ok"] for t in got)
    dec = P.decode("uart", {"TX": res.d("tx")}, baud=115200, parity=parity, data_bits=bits)
    assert b"".join(t.data for t in dec) == data


def test_uart_matches_the_validated_receiver():
    c = Circuit("uart")
    c.add(Host("H", OUT="b", items=[b"Quirket"], dt=10e-6))
    c.add(P.transactor("uart")("T", IN="b", TX="tx", baud=57600))
    c.add(UartRx("RX", RXD="tx", baud=57600))
    c.run(2e-3)
    assert bytes(c.blocks["RX"].received) == b"Quirket"
    assert c.blocks["RX"].framing_errors == 0


def test_ethernet_crc_check_value():
    # CRC-32 (IEEE 802.3) check value of "123456789" is 0xCBF43926
    assert fcs(b"123456789") == (0xCBF43926).to_bytes(4, "little")
    w = wire_bytes(b"\x01" * 14)
    assert len(w) == 8 + 60 + 4 and w[:8] == bytes([0x55] * 7 + [0xD5])


RGMII_NETS = {"TXC": "txc", "TX_CTL": "txctl", **{f"TXD{k}": f"txd{k}" for k in range(4)}}


@pytest.mark.parametrize("speed", [1000, 100])
def test_rgmii_frames_round_trip(speed):
    f1 = mac_frame(b"\xff" * 6, b"\x02\x00\x00\x00\x00\x01", 0x0800, bytes(range(100)))
    f2 = mac_frame(b"\x02\x00\x00\x00\x00\x02", b"\x02\x00\x00\x00\x00\x01", 0x88B5, b"hi")
    c, res = _loop("rgmii", [f1, f2], 40e-6, RGMII_NETS, dt=10e-6, kind="frame", speed=speed)
    got = c.blocks["S"].got
    assert [t.meta["fcs_ok"] for t in got] == [True, True]
    assert got[0].data == f1
    assert got[1].data == f2 + bytes(60 - len(f2))  # padded to the 60-byte minimum
    dec = P.decode("rgmii", {r: res.d(n) for r, n in RGMII_NETS.items()}, speed=speed)
    assert [t.data for t in dec] == [t.data for t in got]
    # 1000 Mb/s: 125 MHz TXC
    rises = res.d("txc").edges(+1)
    assert rises[1] - rises[0] == pytest.approx(8e-9 if speed == 1000 else 40e-9)


def test_rgmii_bad_fcs_is_flagged():
    raw = wire_bytes(b"\x00" * 60)
    bad = raw[:-1] + bytes([raw[-1] ^ 1])
    c = Circuit("eth")
    c.add(P.transactor("rgmii")("T", script=(Transaction("frame", bad, {"raw": True}),),
                                **RGMII_NETS))
    c.add(P.monitor("rgmii")("M", **RGMII_NETS))
    c.run(5e-6)
    assert c.blocks["M"].decoded[0].meta["fcs_ok"] is False


def test_a_scripted_transactor_needs_no_bus():
    c = Circuit("spi")
    c.add(P.transactor("spi")("T", script="9F 00; 03 00 10", start_at=1e-6, rate=10e6,
                                **SPI_NETS))
    c.add(P.monitor("spi")("M", rate=10e6, **SPI_NETS))
    c.run(40e-6)
    assert [t.data for t in c.blocks["M"].decoded] == [b"\x9f\x00", b"\x03\x00\x10"]


def test_a_project_registers_its_own_protocol():
    @P.register
    class Strobe(P.Protocol):
        """Each byte as a pulse count on STB."""

        name = "strobe_test"
        outputs = ("STB",)
        params: ClassVar[dict] = {"t": (1e-7, "s", "pulse half period")}
        idle: ClassVar[dict] = {"STB": 0}

        async def transmit(self, ctx, txn):
            for b in txn.data:
                for _ in range(b):
                    ctx.out("STB", 1)
                    await ctx.delay(ctx.p("t"))
                    ctx.out("STB", 0)
                    await ctx.delay(ctx.p("t"))
                await ctx.delay(10 * ctx.p("t"))

        def on_edge(self, ctx, state, role, level, t):
            if level == 1:
                state["n"] = state.get("n", 0) + 1
                state["gen"] = state.get("gen", 0) + 1
                g = state["gen"]

                def done():
                    if state["gen"] == g:
                        ctx.emit(Transaction("count", bytes([state.pop("n")])))
                ctx.after(5 * ctx.p("t"), done)

    assert "strobe_test" in P.names()
    c = Circuit("x")
    c.add(Host("H", OUT="b", items=[bytes([3, 5])]))
    c.add(P.transactor("strobe_test")("T", IN="b", STB="stb"))
    c.add(P.monitor("strobe_test")("M", STB="stb"))
    c.run(10e-6)
    assert [t.data for t in c.blocks["M"].decoded] == [b"\x03", b"\x05"]


def test_unknown_protocol_names_the_known_ones():
    with pytest.raises(KeyError, match="spi"):
        P.get("nope")


class Recorder(Block):
    """Writes a block of samples, then reads it back."""

    MEM = Bus()

    async def process(self):
        self.replies = []
        self.MEM.send(bytes(range(256)) * 4, kind="write", addr=0x100)
        self.replies.append(await self.MEM.receive())
        self.MEM.send(kind="read", addr=0x100, length=1024)
        self.replies.append(await self.MEM.receive())
        self.MEM.send(kind="read", addr=(1 << 20) - 1, length=2)
        self.replies.append(await self.MEM.receive())


def test_memory_serves_writes_and_reads_with_its_timing():
    from quirket.digital.memory import Memory

    c = Circuit("mem")
    c.add(Recorder("R", MEM="m"))
    c.add(Memory("U9", PORT="m", latency=100e-9, bandwidth=1e9))
    c.run(10e-6)
    w, r, e = c.blocks["R"].replies
    assert w.kind == "write_done" and w.t_end == pytest.approx(100e-9 + 1024e-9)
    assert r.kind == "read_data" and r.data == bytes(range(256)) * 4
    assert r.t_end - r.t_start == pytest.approx(100e-9 + 1024e-9)
    assert e.kind == "error"
    assert c.blocks["U9"].busy_time == pytest.approx(2 * 1124e-9 + 100e-9 + 2e-9)


def test_a_bench_drives_a_protocol_onto_a_board():
    """A bench ``protocol`` drive: SPI from the bench into a board's SPI pins, decoded inside."""
    from quirket.bench import Bench, apply_drives, lanes

    class Target(Block):
        SCK = Digital()
        MOSI = Digital()
        CS = Digital()

    c = Circuit("board")
    c.add(Target("U1", SCK="sck", MOSI="mosi", CS="cs_n"))
    c.add(P.monitor("spi")("MON", SCK="sck", MOSI="mosi", CS="cs_n", rate=10e6))
    spec = {"protocol": "spi", "data": "9F 00; 03 00 10 00", "rate": 10e6, "delay": 1e-6,
            "gap": 1e-6, "pins": {"MOSI": "mosi", "CS": "cs_n"}}
    bench = Bench.from_config("flash", {"drive": {"sck": spec}})
    added = apply_drives(c, bench, 20e-6)
    assert added == ["BENCH_sck"]
    c.run(20e-6)
    assert [t.data for t in c.blocks["MON"].decoded] == [b"\x9f\x00", b"\x03\x00\x10\x00"]
    row = lanes({"sck": spec}, 20e-6)[0]
    assert row["kind"] == "protocol" and [b[2] for b in row["bus"]] == ["9F 00", "03 00 10 00"]
    assert row["bus"][0][0] == pytest.approx(1e-6)


def test_a_bench_protocol_drive_is_checked_on_load():
    from quirket.bench import Bench

    with pytest.raises(ValueError, match="no protocol"):
        Bench.from_config("b", {"drive": {"x": {"protocol": "nope", "data": "00"}}})
    with pytest.raises(ValueError, match="not \\['speed'\\]"):
        Bench.from_config("b", {"drive": {"x": {"protocol": "spi", "data": "00",
                                                 "speed": 1}}})
    with pytest.raises(ValueError, match="hex"):
        Bench.from_config("b", {"drive": {"x": {"protocol": "spi", "data": "zz"}}})
