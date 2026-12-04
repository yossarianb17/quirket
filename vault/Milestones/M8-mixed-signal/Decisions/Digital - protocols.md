# Decisions: digital / protocols

## 2026-12-04: One protocol description gives transactor, monitor, decoder and bench drive

- **What:** `quirket.digital.protocols`: a `Protocol` names its signal roles, settings, idle
  levels, a `transmit` coroutine (transaction to pins) and an `on_edge` receiver (pins to
  transactions). From it: `transactor(name)` (Bus IN, or a `script`, to pins; VCC/GND for
  analog loads), `monitor(name)` (pins to Bus OUT and `.decoded`), `decode(name, traces)`
  (the monitor replayed on a finished run's traces) and a bench drive
  `{protocol = "spi", data = "9F 00; 03 00 10", pins = {...}, ...settings}`. Registry:
  `register()` from a project, or the `quirket.protocols` entry point group. Built in: uart
  (parity, data bits, stop bits), spi (modes 0-3, bit order, CS polarity, MISO read back),
  qspi (quad, write), rgmii (1000 DDR and 10/100, Ethernet preamble, SFD, padding, FCS).
  Also `quirket.digital.memory.Memory`: a transaction-level RAM/flash with latency,
  bandwidth and program time.
- **Why:** Gap 3 of [[M8-mixed-signal]]. Ethernet into an FPGA, SPI/QSPI parts, memory
  traffic, each needed both as stimulus and as a check, and at either level. Writing the
  receiver once and replaying it for post-run decoding keeps live and offline decoding the
  same. Nothing in it knows a board.
- **Evidence:** `tests/test_protocols.py`: SPI all four modes and both bit orders round trip
  live and decoded; MISO read back; QSPI; UART with parity and 7 bits, and against the
  validated `UartRx`; CRC-32 check value 0xCBF43926; RGMII frames at 1000 and 100 Mb/s with
  FCS checked and a bad FCS flagged; a project-registered protocol; bench drives; memory
  timing.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none
- **Open:** I2C stays on its own controller/target (`quirket.digital.i2c`), not yet a
  registry entry; RGMII clock runs only around frames; DDR memory, PCIe, USB not started.

## History
| date | decision | replaced because | who |
|---|---|---|---|
