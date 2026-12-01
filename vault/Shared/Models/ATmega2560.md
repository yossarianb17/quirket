# ATmega2560

- **Datasheet:** Atmel 2549Q-AVR-02/2014 (ATmega640/1280/1281/2560/2561). The PDF could not be
  read from this container (host refused); values marked "memory" are unverified.
- **Block:** `quirket.parts.microchip.ATmega2560` (pins VCC, GND, TXD0-3, RXD0-3, PK0-7, PC1/3/5/7,
  PD7, PG1). Soft UART pins and channel order are parameters (`soft_pins`, `channel_order`).
- **Arduino Mega pin map** (`MEGA_PINS`): D14-D19 = TXD3/RXD3, TXD2/RXD2, TXD1/RXD1; D30, D32,
  D34, D36 = PC7, PC5, PC3, PC1; D38 = PD7; D40 = PG1; A8-A15 = PK0-PK7 (memory, unverified).

| Item | Value | Source |
|---|---|---|
| USART baud | f/(16(UBRR+1)); U2X: f/(8(UBRR+1)) | USART chapter (standard) |
| RX sampling | 16 (or 8) samples per bit, majority of samples 8, 9, 10 (4, 5, 6) | USART chapter |
| 115.2k at 16 MHz | UBRR 8 (-3.5 %), U2X UBRR 16 (+2.1 %) | UBRR examples table |
| ICC active, 16 MHz, 5 V | 14 mA used | memory, unverified |
| TQFP-100 pins | VCC 10/31/61/80, GND 11/32/62/81, AGND 99, AVCC 100, RXD0 2, TXD0 3, RXD2 12, TXD2 13, RESET 30, XTAL2 33, XTAL1 34, RXD1 45, TXD1 46, RXD3 63, TXD3 64, PK7..PK0 82..89, PD7 50, PG1 52, PC1 54, PC3 56, PC5 58, PC7 60 | memory, unverified |

**Validation status:** USART framing and baud error checked by decoding in the M2 run; no
reference comparison of ICC yet.
