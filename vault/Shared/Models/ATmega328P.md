# ATmega328P

- **Datasheet:** Atmel-42735B ATmega328/P, 11/2016 (fab.cba.mit.edu mirror), read 2026-12-03.
  The copy stops in Sec. 12.6.6: Sec. 26 (TWI) and Sec. 32 (electrical) were not read.
- **Block:** `quirket.parts.microchip.ATmega328P` (TQFP-32 pins, Table 6-1). Behavioural:
  Python `firmware(mcu)` drives port pins (`out`, `read`, `wait`) and the TWI controller on
  PC4 (SDA, 27) / PC5 (SCL, 28) through `quirket.digital.i2c`.

| Item | Value | Source |
|---|---|---|
| TQFP-32 pins | PD3 1, PD4 2, GND 3/5/21, VCC 4/6, XTAL1 7, XTAL2 8, PD5-7 9-11, PB0-5 12-17, AVCC 18, ADC6 19, AREF 20, ADC7 22, PC0-5 23-28, RESET 29, PD0-2 30-32 | Table 6-1 |
| Speed grade | 0-4 MHz at 1.8-5.5 V, 0-10 MHz at 2.7-5.5 V, 0-20 MHz at 4.5-5.5 V; linear between (`atmega328_max_clock`) | p.1 features |
| TWI SCL | f_cpu / (16 + 2 TWBR prescaler) (`twi_bit_rate`) | Sec. 26.5.2, not in the copy read: confirm |

**Assumptions:** `i_cc` = 5 mA is a placeholder (Sec. 32 not read). The CPU is not emulated:
firmware timing is what the Python awaits; interrupts, USART, ADC and timers are not modelled.

**Validation status:** pin map from Table 6-1; the TWI against the I2C target in
`tests/test_mixed_signal_parts.py`. The speed-grade corners need Sec. 32.3 to confirm.
