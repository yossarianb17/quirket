"""Microchip models: ATmega2560 and ATmega328P (behavioral MCUs), MCP4725 DAC and 24CW640
EEPROM (I2C).

MCP4725: Microchip DS22039D. 24CW640: Microchip DS20005772C (May 2023).

ATmega2560: supply pins, four hardware USARTs, GPIO soft UARTs.

Datasheet: Atmel ATmega640/1280/1281/2560/2561, see vault/Shared/Models/ATmega2560.md for the
revision and every number used here. The model is behavioral at its pins: the CPU is not
emulated. "Firmware" is a Python coroutine given as the ``firmware`` parameter; it talks to
``mcu.usart[n]`` (hardware) and ``mcu.soft[n]`` (bit-banged on port K) objects.

USART timing follows the datasheet: baud from UBRR and U2X, receiver start-bit detection and
data sampling on the oversampling clock (16 or 8 samples per bit) with a majority vote of the
three centre samples.
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from quirket.core.block import Analog, Block, Digital, Param
from quirket.digital.i2c import I2CTarget

# TQFP-100 pin numbers (see the model note for the source table)
PINS_TQFP100 = {
    "VCC": ("10", "31", "61", "80"),
    "GND": ("11", "32", "62", "81", "99"),
    "AVCC": ("100",),
    "RXD0": "2", "TXD0": "3",
    "RXD2": "12", "TXD2": "13",
    "RESET": "30", "XTAL2": "33", "XTAL1": "34",
    "RXD1": "45", "TXD1": "46",
    "RXD3": "63", "TXD3": "64",
    "PK7": "82", "PK6": "83", "PK5": "84", "PK4": "85",
    "PK3": "86", "PK2": "87", "PK1": "88", "PK0": "89",
    "PD7": "50", "PG1": "52", "PC1": "54", "PC3": "56", "PC5": "58", "PC7": "60",
}

# Arduino Mega 2560 R3 pin names -> ATmega2560 port pins (Arduino variant "mega" pin map)
MEGA_PINS = {
    "D0": "RXD0", "D1": "TXD0", "D14": "TXD3", "D15": "RXD3", "D16": "TXD2", "D17": "RXD2",
    "D18": "TXD1", "D19": "RXD1", "D30": "PC7", "D32": "PC5", "D34": "PC3", "D36": "PC1",
    "D38": "PD7", "D40": "PG1", "A8": "PK0", "A9": "PK1", "A10": "PK2", "A11": "PK3",
    "A12": "PK4", "A13": "PK5", "A14": "PK6", "A15": "PK7",
}


def ubrr_for(baud: float, f_cpu: float, u2x: bool) -> int:
    div = 8 if u2x else 16
    return max(0, round(f_cpu / (div * baud) - 1))


class Usart:
    """One USART, 8N1. ``write(data)`` queues bytes; ``received`` collects decoded bytes."""

    def __init__(self, mcu: ATmega2560, n: int, txd: str, rxd: str):
        self.mcu, self.n, self.txd_name, self.rxd_name = mcu, n, txd, rxd
        self.received = bytearray()
        self.rx_times: list[float] = []
        self.framing_errors = 0
        self.sent = bytearray()
        self.bits: list[tuple[float, int]] = []
        self._queue: list[int] = []
        self._wake = None
        self.configure(115_200, u2x=False)

    def configure(self, baud: float, u2x: bool = False, ubrr: int | None = None):
        self.u2x = u2x
        self.ubrr = ubrr_for(baud, self.mcu.f_cpu, u2x) if ubrr is None else ubrr
        self.samples = 8 if u2x else 16
        self.t_sample = (self.ubrr + 1) / self.mcu.f_cpu  # oversampling clock period
        self.t_bit = self.samples * self.t_sample
        self.baud_actual = 1.0 / self.t_bit
        self.baud_error = self.baud_actual / baud - 1.0

    def write(self, data: bytes):
        self._queue.extend(data)

    # transmitter ------------------------------------------------------------------------------
    async def _tx(self):
        pin = self.mcu.pin(self.txd_name)
        pin.set(1)
        while True:
            while not self._queue:
                await self.mcu.delay(self.t_bit)
            byte = self._queue.pop(0)
            # frames start on a bit-clock edge, as the hardware's baud generator does
            t = self.mcu.now
            k = math.ceil(t / self.t_bit - 1e-9)
            if k * self.t_bit > t:
                await self.mcu.delay(k * self.t_bit - t)
            for bit in [0] + [(byte >> i) & 1 for i in range(8)] + [1]:
                self.bits.append((self.mcu.now, bit))
                pin.set(bit)
                await self.mcu.delay(self.t_bit)
            self.sent.append(byte)

    # receiver ---------------------------------------------------------------------------------
    async def _rx(self):
        pin = self.mcu.pin(self.rxd_name)
        ts, ns = self.t_sample, self.samples
        centre = (7, 8, 9) if ns == 16 else (3, 4, 5)  # samples 8,9,10 (or 4,5,6), 1-based
        while True:
            await self.mcu.edge(pin, 0)
            # the falling edge is seen at the next oversampling clock tick
            t_det = math.ceil(self.mcu.now / ts - 1e-9) * ts
            t0 = t_det  # sample 1 of the start bit

            async def vote(bit_index, t0=t0):
                vals = []
                for s in centre:
                    t_s = t0 + (bit_index * ns + s) * ts
                    await self.mcu.delay(max(0.0, t_s - self.mcu.now))
                    vals.append(1 if pin.value == 1 else 0)
                return 1 if sum(vals) >= 2 else 0

            if await vote(0) != 0:
                continue  # noise, not a start bit
            byte = 0
            for i in range(8):
                byte |= await vote(i + 1) << i
            stop = await vote(9)
            if stop != 1:
                self.framing_errors += 1
            self.received.append(byte)
            self.rx_times.append(self.mcu.now)


class SoftUart(Usart):
    """Bit-banged UART on GPIO: ideal bit timing at the requested baud, mid-bit sampling."""

    def configure(self, baud: float, u2x: bool = False, ubrr: int | None = None):
        self.u2x, self.ubrr = False, None
        self.samples = 16
        self.t_bit = 1.0 / baud
        self.t_sample = self.t_bit / 16
        self.baud_actual, self.baud_error = baud, 0.0


class ATmega2560(Block):
    """ATmega2560 at its pins: VCC/GND current, USART0-3 pins, PK0-PK7 soft UART pins, and
    port pins driven as plain outputs (``gpio``, e.g. ``{"PG1": 1}`` for a driver enable).

    Soft UART n (0-3) transmits on PKn and receives on PK(n+4) (assumption for rev C channels
    5-8, flagged in the board note).
    """

    VCC = Analog(number="10")
    GND = Analog(number="11")
    TXD0 = Digital(out=True, number="3")
    RXD0 = Digital(number="2")
    TXD1 = Digital(out=True, number="46")
    RXD1 = Digital(number="45")
    TXD2 = Digital(out=True, number="13")
    RXD2 = Digital(number="12")
    TXD3 = Digital(out=True, number="64")
    RXD3 = Digital(number="63")
    PK0 = Digital(out=True, number="89")
    PK1 = Digital(out=True, number="88")
    PK2 = Digital(out=True, number="87")
    PK3 = Digital(out=True, number="86")
    PK4 = Digital(number="85")
    PK5 = Digital(number="84")
    PK6 = Digital(number="83")
    PK7 = Digital(number="82")
    PC1 = Digital(out=True, number="54")
    PC3 = Digital(out=True, number="56")
    PC5 = Digital(out=True, number="58")
    PC7 = Digital(out=True, number="60")
    PD7 = Digital(out=True, number="50")
    PG1 = Digital(out=True, number="52")

    f_cpu = Param(16e6, "Hz", "CPU clock (16 MHz on the Arduino Mega 2560)")
    i_cc = Param(20e-3, "A", "active supply current, 16 MHz, 5 V, typ (2549Q fig. 32-2, I/O "
                 "modules off)")
    i_usart = Param(0.44e-3, "A", "added per USART in use at 16 MHz, 5 V, typ (2549Q table "
                    "32-1: 220 uA at 8 MHz, scaled with clock)")
    gpio = Param({}, "", "port pin -> 'input' (not driven), 0 / 1, or [[t, level], ...]")
    baud = Param(115_200, "bit/s", "baud rate for all USARTs and soft UARTs")
    u2x = Param(True, "", "USART double speed (smaller baud error at 115.2k / 16 MHz)")
    firmware = Param(None, "", "async callable(mcu) run from t = 0")
    soft_pins = Param((("PK0", "PK4"), ("PK1", "PK5"), ("PK2", "PK6"), ("PK3", "PK7")), "",
                      "soft UARTs as (TX pin, RX pin) pairs")
    channel_order = Param(("USART0", "USART1", "USART2", "USART3", "SOFT0", "SOFT1", "SOFT2",
                           "SOFT3"), "", "which UARTs channels() returns, in order")

    def build(self, b):
        n_usart = sum(1 for n in range(4)
                      if self.pin(f"TXD{n}").connected or self.pin(f"RXD{n}").connected)
        b.isource(self.VCC, self.GND, self.i_cc + n_usart * self.i_usart)

    async def _gpio(self, name, spec):
        pin = self.pin(name)
        if spec == "input":
            return
        if isinstance(spec, (int, bool)):
            pin.set(int(spec))
            return
        for t, level in sorted(spec):
            if t > self.now:
                await self.delay(t - self.now)
            pin.set("Z" if level == "input" else int(level))

    async def process(self):
        self.usart = [Usart(self, n, f"TXD{n}", f"RXD{n}") for n in range(4)]
        self.soft = [SoftUart(self, n, tx, rx) for n, (tx, rx) in enumerate(self.soft_pins)]
        for u in self.usart:
            u.configure(self.baud, u2x=self.u2x)
        for u in self.soft:
            u.configure(self.baud)
        for u in self.usart + self.soft:
            if self.pin(u.txd_name).connected:
                self._kernel.start(u._tx())
            if self.pin(u.rxd_name).connected:
                self._kernel.start(u._rx())
        for name, spec in (self.gpio or {}).items():
            if self.pin(name).connected:
                self._kernel.start(self._gpio(name, spec))
        if self.firmware is not None:
            await self.firmware(self)

    def channels(self):
        """The UARTs named by ``channel_order`` (default USART0-3 then soft UART 0-3)."""
        pick = {f"USART{i}": u for i, u in enumerate(self.usart)}
        pick.update({f"SOFT{i}": u for i, u in enumerate(self.soft)})
        return [pick[name] for name in self.channel_order]


# ATmega328P -----------------------------------------------------------------------------------
# Atmel-42735B (ATmega328/P datasheet, 11/2016). Model note: vault/Shared/Models/ATmega328P.md.
PINS_TQFP32 = {
    "PD3": "1", "PD4": "2", "PD5": "9", "PD6": "10", "PD7": "11", "PD0": "30", "PD1": "31",
    "PD2": "32", "PB0": "12", "PB1": "13", "PB2": "14", "PB3": "15", "PB4": "16", "PB5": "17",
    "PC0": "23", "PC1": "24", "PC2": "25", "PC3": "26", "PC4": "27", "PC5": "28",
}


def atmega328_max_clock(vcc: float) -> float:
    """Highest safe clock (Hz) at supply ``vcc``: the speed grade, linear between 4 MHz at
    1.8 V, 10 MHz at 2.7 V and 20 MHz at 4.5 V (Atmel-42735B features list, p.1; the speed
    grade figure in Sec. 32.3 draws the same corners)."""
    pts = [(1.8, 4e6), (2.7, 10e6), (4.5, 20e6)]
    if vcc < pts[0][0]:
        return 0.0
    if vcc >= pts[-1][0]:
        return pts[-1][1]
    return float(np.interp(vcc, [v for v, _ in pts], [f for _, f in pts]))


def twi_bit_rate(f_cpu: float, scl_hz: float, prescaler: int = 1) -> tuple[int, float]:
    """TWBR for an SCL rate and the rate it gives: SCL = f_cpu / (16 + 2 TWBR prescaler)
    (Atmel-42735B Sec. 26.5.2, the TWI bit-rate generator)."""
    twbr = max(0, min(255, round((f_cpu / scl_hz - 16) / (2 * prescaler))))
    return twbr, f_cpu / (16 + 2 * twbr * prescaler)


class ATmega328P(Block):
    """ATmega328P, TQFP-32, behavioural at its pins: port pins driven by Python firmware, and
    the TWI (I2C) controller on PC4 (SDA) / PC5 (SCL).

    ``firmware`` is ``async def fw(mcu)``. It may call ``mcu.out(pin, level)`` (0, 1, or
    'input' for a released pin), ``mcu.read(pin)``, ``await mcu.wait(seconds)``,
    ``mcu.twi_init(scl_hz)`` and ``await mcu.twi.write(address, data)`` /
    ``read`` / ``write_read`` (see :class:`quirket.digital.i2c.I2CController`). The CPU is not
    emulated, so the firmware's own timing is what the Python code awaits.
    """

    category = "mcu"

    VCC = Analog(number="4")
    GND = Analog(number="3")
    AVCC = Analog(number="18")
    AREF = Analog(number="20")
    ADC6 = Analog(number="19")
    ADC7 = Analog(number="22")
    XTAL1 = Analog(number="7")
    XTAL2 = Analog(number="8")
    RESET = Digital(number="29")
    PD3 = Digital(out=True, number="1")
    PD4 = Digital(out=True, number="2")
    PD5 = Digital(out=True, number="9")
    PD6 = Digital(out=True, number="10")
    PD7 = Digital(out=True, number="11")
    PD0 = Digital(out=True, number="30")
    PD1 = Digital(out=True, number="31")
    PD2 = Digital(out=True, number="32")
    PB0 = Digital(out=True, number="12")
    PB1 = Digital(out=True, number="13")
    PB2 = Digital(out=True, number="14")
    PB3 = Digital(out=True, number="15")
    PB4 = Digital(out=True, number="16")
    PB5 = Digital(out=True, number="17")
    PC0 = Digital(out=True, number="23")
    PC1 = Digital(out=True, number="24")
    PC2 = Digital(out=True, number="25")
    PC3 = Digital(out=True, number="26")
    PC4 = Digital(out=True, number="27")
    PC5 = Digital(out=True, number="28")

    f_cpu = Param(16e6, "Hz", "CPU clock (from the crystal or oscillator on XTAL1)")
    i_cc = Param(5e-3, "A", "supply current (assumption: Sec. 32 typical figures were not in "
                 "the copy read; give a measured or datasheet value)")
    twi_rate = Param(100e3, "Hz", "TWI SCL rate set at reset (firmware may call twi_init)")
    firmware = Param(None, "", "async callable(mcu) run from t = 0")

    def build(self, b):
        b.isource(self.VCC, self.GND, self.i_cc)

    def out(self, name: str, level):
        """Drive a port pin: 0, 1, or 'input' (released, high impedance)."""
        self.pin(name).set("Z" if level == "input" else int(level))

    def read(self, name: str):
        return self.pin(name).value

    def wait(self, seconds: float):
        return self.delay(seconds)

    def twi_init(self, scl_hz: float, prescaler: int = 1) -> float:
        """Set the TWI bit rate as the hardware would (TWBR rounding); returns the SCL rate."""
        self.twbr, rate = twi_bit_rate(self.f_cpu, scl_hz, prescaler)
        self.twi.rate = rate
        return rate

    async def process(self):
        from quirket.digital.i2c import I2CController

        self.twi = I2CController(self, self.PC5, self.PC4, self.twi_rate)
        if self.firmware is not None:
            await self.firmware(self)


# I2C peripherals -----------------------------------------------------------------------------
class MCP4725(Block):
    """MCP4725 12-bit DAC with EEPROM, I2C, SOT-23-6 (DS22039D: 1 VOUT, 2 VSS, 3 VDD, 4 SDA,
    5 SCL, 6 A0).

    Address 1100 A2 A1 A0 with A2 A1 set at the factory (``address`` is the 7-bit address with
    A0 low; A0 high adds 1). Commands (DS22039D, write commands): fast write (two bytes, C2 C1 = 00:
    PD1 PD0 D11-D8, then D7-D0, repeatable), write DAC register (C2 C1 C0 = 010) and write DAC
    register and EEPROM (011), three bytes each: command with PD1 PD0, D11-D4, D3-D0 in the
    high nibble. A read returns status (RDY, POR, PD1 PD0), the DAC register (two bytes) and
    the EEPROM (two bytes). The output follows each write after the last data byte's ACK.

    VOUT = VDD x code / 4096 behind ``r_out`` (1 ohm typ), slewing at ``slew``; power-down
    modes 01 / 10 / 11 turn the amplifier off and load VOUT with 1k / 100k / 500k to VSS. At
    power-up the DAC register loads the EEPROM (``eeprom``, factory 0x800 mid-scale, PD 00).
    Not modelled: the EEPROM write time (RDY stays 1), general-call reset and wake-up, the
    output's finite swing near the rails, offset and gain errors, supply current.
    """

    category = "ic"

    VOUT = Analog(number="1")
    VSS = Analog(number="2")
    VDD = Analog(number="3")
    SDA = Digital(open_drain=True, number="4")
    SCL = Digital(number="5")
    A0 = Digital(number="6")
    out_gnd = "VSS"

    address = Param(0x62, "", "7-bit address with A0 low: 0x60 + A2 A1 option (DS22039D; "
                    "MCP4725A1 = 0x62)")
    eeprom = Param(0x800, "", "DAC code stored in EEPROM, loaded at power-up (factory 0x800)")
    eeprom_pd = Param(0, "", "power-down bits stored in EEPROM (factory 00)")
    r_out = Param(1.0, "ohm", "output resistance, typ (DS22039D, DC characteristics)")
    slew = Param(0.55e6, "V/s", "output slew rate, typ (DS22039D, AC characteristics)")
    vdd = Param(5.0, "V", "supply the slew time is figured for (full scale over VDD / slew)")
    v_ih = Param(3.5, "V", "SCL / SDA high threshold 0.7 VDD at VDD 5 V (DS22039D)")
    v_il = Param(1.5, "V", "SCL / SDA low threshold 0.3 VDD at VDD 5 V (DS22039D)")

    PD_LOADS: ClassVar[dict] = {1: 1e3, 2: 100e3, 3: 500e3}  # DS22039D, power-down bits

    def build(self, b):
        self.code, self.pd = int(self.eeprom) & 0xFFF, int(self.eeprom_pd) & 3
        self.out = b.driver(self.VOUT, rail_hi=self.VDD, rail_lo=self.VSS, r_up=self.r_out,
                            r_dn=self.r_out, t_rise=max(1e-12, self.vdd / self.slew),
                            init=self.code / 4096.0, enable=self.pd == 0)
        self.loads = {m: b.switch(self.VOUT, self.VSS, r, init=int(self.pd == m))
                      for m, r in self.PD_LOADS.items()}
        self.history: list[tuple[float, int, int]] = [(0.0, self.code, self.pd)]

    def _apply(self, code, pd, t):
        code, pd = int(code) & 0xFFF, int(pd) & 3
        if pd != self.pd:
            self.out.enable(pd == 0)
            for m, sw in self.loads.items():
                sw.set(int(pd == m))
        if code != self.code:
            self.out.to(code / 4096.0)
        self.code, self.pd = code, pd
        self.history.append((t, code, pd))

    async def process(self):
        self._cmd: list[int] = []

        def on_write(byte, index, t):
            if index == 0:
                self._cmd = []
            self._cmd.append(byte)
            c = self._cmd
            if c[0] >> 6 == 0:  # fast mode: pairs of bytes
                if len(c) % 2 == 0:
                    hi, lo = c[-2], c[-1]
                    self._apply(((hi & 0x0F) << 8) | lo, (hi >> 4) & 3, t)
            elif len(c) == 3 and c[0] >> 5 in (2, 3):
                self._apply((c[1] << 4) | (c[2] >> 4), (c[0] >> 1) & 3, t)
                if c[0] >> 5 == 3:
                    self.eeprom, self.eeprom_pd = self.code, self.pd
            return True

        def on_read(index, t):
            ee = int(self.eeprom) & 0xFFF
            data = [0x80 | 0x40 | (self.pd << 1), self.code >> 4, (self.code & 0xF) << 4,
                    (int(self.eeprom_pd) << 5) | (ee >> 8), ee & 0xFF]
            return data[index] if index < len(data) else 0xFF

        a0 = 1 if self.A0.connected and self.A0.value == 1 else 0
        self.bus = I2CTarget(self, self.SCL, self.SDA, int(self.address) + a0, on_write, on_read)
        self.bus.start()

    def vout(self, vdd: float | None = None) -> float:
        """The ideal output for the present code (no load)."""
        return (self.vdd if vdd is None else vdd) * self.code / 4096.0 if self.pd == 0 else 0.0


class EEPROM24CW(Block):
    """24CW640 64-Kbit I2C serial EEPROM (DS20005772C), SOT-23-5 pins: 1 SCL, 2 VSS, 3 SDA,
    4 VCC, 5 NC.

    Address 1010 plus the three HAR bits, preset 000 on the 24CWxxx0 (0x50). Two address bytes
    (13 bits used), then data written into 32-byte pages (the address wraps within the page);
    the write cycle starts at STOP and lasts ``t_wc`` (5 ms max), during which the part NACKs its
    address (ACK polling). Reads continue from the address counter, which rolls over the
    array. Contents start erased (0xFF) unless ``contents`` gives bytes from address 0. The
    configuration register (HAR changes, software write protection) is not modelled.
    """

    category = "ic"

    SCL = Digital(number="1")
    VSS = Analog(number="2")
    SDA = Digital(open_drain=True, number="3")
    VCC = Analog(number="4")
    out_gnd = "VSS"

    address = Param(0x50, "", "7-bit address: 1010 + HAR preset 000 (24CWxxx0)")
    size = Param(8192, "B", "array size: 64 Kbit (24CW640)")
    page = Param(32, "B", "page size (DS20005772C)")
    t_wc = Param(5e-3, "s", "write cycle time, max (DS20005772C)")
    contents = Param(b"", "", "initial contents from address 0 (the rest erased, 0xFF)")
    v_ih = Param(0.7 * 3.3, "V", "SCL / SDA high threshold 0.7 VCC at 3.3 V")
    v_il = Param(0.3 * 3.3, "V", "SCL / SDA low threshold 0.3 VCC at 3.3 V")

    async def process(self):
        n = int(self.size)
        self.mem = bytearray(b"\xff" * n)
        init = bytes(self.contents or b"")
        self.mem[: len(init)] = init[:n]
        self.ptr, self.busy_until = 0, -1.0
        self._pending: list[tuple[int, int]] = []
        self._addr: list[int] = []

        def on_address(read, t):
            return t >= self.busy_until

        def on_write(byte, index, t):
            if index < 2:
                self._addr.append(byte)
                if index == 1:
                    self.ptr = ((self._addr[0] << 8) | self._addr[1]) % n
                    self._addr = []
                return True
            pg = int(self.page)
            base = self.ptr - self.ptr % pg
            self._pending.append((self.ptr, byte))
            self.ptr = base + (self.ptr + 1 - base) % pg
            return True

        def on_read(index, t):
            v = self.mem[self.ptr]
            self.ptr = (self.ptr + 1) % n
            return v

        def on_stop(t):
            if self._pending:
                for a, v in self._pending:
                    self.mem[a] = v
                self._pending = []
                self.busy_until = t + float(self.t_wc)

        self.bus = I2CTarget(self, self.SCL, self.SDA, int(self.address), on_write, on_read,
                             on_stop, on_address)
        self.bus.start()
