# I2C peripherals (PCA9554A, MCP4725, 24CW640)

Behavioural register maps on `quirket.digital.i2c.I2CTarget`; SDA pins are open drain, so on
an analog bus (a BSS138 level shifter) they pull through a switch and read the bus back.
SCL / SDA thresholds are the part's `v_ih` / `v_il` (0.7 / 0.3 of the supply named in the
parameter text); a `LogicInput` on a net takes the strictest of its inputs'.

| Part | Block | Datasheet | Model |
|---|---|---|---|
| PCA9554A | `ti.PCA9554A` | TI SCPS127F (Mar 2021) | 0x38 + A2-A0; registers input / output (POR FF) / polarity (00) / config (FF); no auto-increment; outputs change t_pv 350 ns after the ACK; inputs pulled up (weak H); r_oh 50 ohm, r_ol 62.5 ohm from VOH 2.6 V at -8 mA and VOL 0.5 V at 8 mA (VCC 3 V limits). INT not modelled. TSSOP-16 PW pins. |
| MCP4725 | `microchip.MCP4725` | Microchip DS22039D | 0x60 + A2 A1 (factory) + A0; fast write, write DAC, write DAC and EEPROM; 5-byte read; VOUT = VDD code / 4096 behind 1 ohm, slew 0.55 V/us; power-down 1k / 100k / 500k to VSS; POR loads the EEPROM (0x800). EEPROM write time, general call not modelled. SOT-23-6. |
| 24CW640 | `microchip.EEPROM24CW` | Microchip DS20005772C (May 2023) | 0x50 (HAR 000); two address bytes; 32-byte pages wrapping; write cycle from STOP for t_wc 5 ms, NACKing its address (ACK polling); erased 0xFF. Configuration register not modelled. SOT-23-5. |

A bench drives such a bus with `SCL = { i2c = "38: 03 7F; 50: 00 10 / 4", sda = "SDA" }`
(`quirket.digital.i2c.I2CScript`); its log is on block `BENCH_<net>`.

**Validation:** `tests/test_io_parts.py`: addresses, ACK polling, read-back, register
effects and DAC slew through a BSS138 shifter with 4.7k pull-ups; the fourth trial board's I2C bench.
