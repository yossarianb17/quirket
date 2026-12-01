# ATmega2560

- **Datasheet:** Atmel 2549Q-AVR-02/2014 (ATmega640/1280/1281/2560/2561), the PDF at
  ww1.microchip.com, read on 2026-12-01. Every pin number and current below is from it.
- **Block:** `quirket.parts.microchip.ATmega2560` (pins VCC, GND, TXD0-3, RXD0-3, PK0-7,
  PC1/3/5/7, PD7, PG1). Soft UART pins and channel order are parameters (`soft_pins`,
  `channel_order`); other port pins are driven by `gpio` (input / 0 / 1 / timed steps).
- **Arduino Mega pin map** (`MEGA_PINS`): D14-D19 = TXD3/RXD3 (PJ1/PJ0), TXD2/RXD2 (PH1/PH0),
  TXD1/RXD1 (PD3/PD2); D30, D32, D34, D36 = PC7, PC5, PC3, PC1; D38 = PD7; D40 = PG1;
  A8-A15 = PK0-PK7. Checked against ArduinoCore-avr `variants/mega/pins_arduino.h` at commit
  11b9130 (master, 2026-12-01).

| Item | Value | Source |
|---|---|---|
| USART baud | f/(16(UBRR+1)); U2X: f/(8(UBRR+1)) | USART chapter |
| RX sampling | 16 (or 8) samples per bit, majority of samples 8, 9, 10 (4, 5, 6) | USART chapter |
| 115.2k at 16 MHz | UBRR 8 (-3.5 %), U2X UBRR 16 (+2.1 %) | UBRR examples table |
| ICC active, 8 MHz, 5 V | 10 typ, 14 max mA | DC characteristics |
| ICC active, 16 MHz, 5 V | about 20 mA typ (read off the curve, +/-1 mA); used `i_cc` = 20 mA | fig. 32-2, 25 C, I/O modules off |
| USART module current | 220 uA each at 8 MHz, 5 V; used 0.44 mA per USART in use at 16 MHz (linear in f) | table 32-1 |
| TQFP-100 pins | VCC 10/31/61/80, GND 11/32/62/81/99, AVCC 100, RXD0 2, TXD0 3, RXD2 12, TXD2 13, RESET 30, XTAL2 33, XTAL1 34, RXD1 45, TXD1 46, RXD3 63, TXD3 64, PK7..PK0 82..89, PD7 50, PG1 52, PC1 54, PC3 56, PC5 58, PC7 60 | fig. 1-1 |

Pin 99 is a plain GND pin in fig. 1-1 (an earlier note called it AGND).

**Validation status:** USART framing and baud error checked by decoding in the M2 and rev C
runs. ICC is the datasheet's typical curve, not a measurement; on rev C the MCU is on the
Mega's own supply, so it does not enter the shield's 5 V figure.
