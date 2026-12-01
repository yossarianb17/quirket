---
## 2026-12-01: the real rev C simulates as a Mega half shield: MCU as a fixture, pull-ups as weak digital pulls

- **What:** `boards/rs422_uart_revC/quirket.toml` simulates Sam's rev C KiCad 9 project
  (`kicad/`, from his upload of 2026-12-01). The ATmega2560 is on the Arduino Mega, not the
  shield, so the `arduino_mega` fixture attaches it to header A1 by Arduino pin name: CH1-CH3 on
  Serial1-3 (D18/D19, D16/D17, D14/D15), CH4-CH8 soft UARTs (TX D30-D38, RX A8-A12), as in the
  board README. The MCU has its own supply (V_MEGA) so V5 is the shield's draw. The 10 k
  TXD pull-ups (R1-R8) sit on digital nets and become weak 'H' pulls (`Pull`,
  `bridge_pull_resistors`). The LED is a diode fitted to LTST-C191KGKT VF 2.0 V at 20 mA. The
  netlist is the committed KiCad 9 export, because kicad-cli 7 here cannot read KiCad 9 files.
- **Assumptions (confirmed: no):** soft UARTs are ideal and all five run full duplex at once
  (Arduino SoftwareSerial listens on one port at a time, design review finding 1); AM26C31
  enables not modelled (DE pulled high = enabled); pull-up current while a line is low not
  modelled (at most 0.5 mA per line); LED and the ATmega PC/PD/PG pin numbers from memory;
  far end and cable as in M2 (10 m lossless, 120 ohm + 1 k bias, own supply).
- **Why:** the reconstruction had the MCU on the board; the real design is a shield.
- **Evidence:** [[Run 20261201-revc-gate]]: all parts mapped or flagged, cross-check clean, 291
  pads match the design's fab Gerbers, 16 pair skews match its `pair_skew.txt`, 8 channels both
  ways with 0 errors, shield 5 V 273.0 mA in traffic against ~300 mA.
- **Who decided:** Claude, confirmed: no (Sam supplied the project)
- **Supersedes:** the reconstructed netlist as the rev C board of record (kept as
  `reconstructed.quirket.toml` for the M2 run)

## History
| date | decision | replaced because | who |
|---|---|---|---|
