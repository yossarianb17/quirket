---
## 2026-12-01: rev C driver enables modelled; part pins and values checked against datasheets

- **What:** `boards/rs422_uart_revC/quirket.toml` simulates Sam's rev C KiCad 9 project
  (`kicad/`, committed KiCad 9 netlist export) as a Mega half shield: the `arduino_mega`
  fixture puts the ATmega2560 on header A1 by Arduino pin name (CH1-CH3 Serial1-3, CH4-CH8
  soft UARTs, TX D30-D38, RX A8-A12) on its own supply V_MEGA, so V5 is the shield's draw; 10 k
  pull-ups on digital nets are weak 'H' pulls. New: the AM26C31 G / G# enables are modelled
  (SLLS103P table 7-1, tPZx 10 ns, tPxZ 7 ns typ). On rev C, G of U1 and U2 is net DE (Mega
  D40 = PG1, R9 10 k pull-up), G# is tied to +5V, so the drivers run only while DE is high.
  `quirket.toml` sets `gpio = { D40 = "input" }` (the reset state; R9 enables the drivers, as
  the board README says); a sketch that drives D40 is described with `"high"`, `"low"` or timed
  steps. R9 becomes a weak 'H' pull; enables strapped to a rail become `Tie` blocks
  (`tie_rail_inputs`). Pin numbers and values now cite datasheets: AM26C31 SLLS103P (all rows
  confirmed), ATmega2560 2549Q (all TQFP-100 pins confirmed; ICC 20 mA at 16 MHz from fig.
  32-2), Arduino Mega pin map (ArduinoCore-avr pins_arduino.h, commit 11b9130), LED
  LTST-C191KGKT DS22-2000-228 rev L (VF 1.9-2.4 V; about 2.0 V at 20 mA on fig. 2).
- **Assumptions still open (confirmed: no):** soft UARTs are ideal and all five run full
  duplex at once (design review finding 1); the sketch leaves D40 as an input; pull-up current
  while a line or DE is held low not modelled (0.5 mA each); receiver enables (U3, U4, strapped
  on) and AM26C31 off-state leakage not modelled; LED n = 2; ATmega ICC is a typical curve
  read by eye (+/-1 mA, MCU on its own supply so not in the shield figure); far end and cable
  as in M2 (10 m lossless, 120 ohm + 1 k bias, own supply).
- **Why:** with the enables open, results described a board whose drivers could not be turned
  off; the "from memory" pin numbers could hide a wrong mapping.
- **Evidence:** [[Run 20261201-revc-gate-2]] (all checks pass; with DE low no far end decodes
  a byte, far receiver inputs stay at 0.282 V idle bias, receive channels clean, shield 5 V
  43.2 mA; with DE high 273.0 mA as before); [[Run 20261201-am26c31-enable]]; model notes
  [[AM26C31]], [[ATmega2560]], [[LTST-C191KGKT]].
- **Who decided:** Claude, confirmed: no (Sam asked for the datasheet check and the enable
  model by choosing the recommended next step: "execute next steps")
- **Supersedes:** 2026-12-01 "the real rev C simulates as a Mega half shield" (History;
  full text in git history)

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | Real rev C as a Mega half shield: MCU fixture on A1, pull-ups as weak digital pulls, LED model, AM26C31 enables not modelled, pin numbers from memory | enables now modelled; pins and values checked against datasheets | Claude, confirmed: no |
