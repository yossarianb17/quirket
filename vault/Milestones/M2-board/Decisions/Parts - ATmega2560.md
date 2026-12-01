# Decisions: parts / ATmega2560

## 2026-12-01: Behavioral ATmega2560 at its pins; supply current and pins from datasheet 2549Q

- **What:** No CPU emulation. VCC draws a constant 20 mA (2549Q fig. 32-2, 16 MHz, 5 V,
  typ) plus 0.44 mA per USART in use (table 32-1, 220 uA at 8 MHz scaled with clock). USART0-3
  use baud = f/(16(UBRR+1)) or f/(8(UBRR+1)) with U2X, start-bit detection on the sample clock
  and a 3-sample majority vote at the bit centre; 115.2 kbit/s at 16 MHz uses U2X = 1 (UBRR
  16, +2.1 %). Soft UARTs on port K have ideal timing. Other port pins can be driven as plain
  outputs (`gpio`). Firmware is an async Python function. TQFP-100 pin numbers per fig. 1-1.
- **Why:** The datasheet became readable (through the desktop browser, 2026-12-01). The table
  gives 10 mA typ / 14 mA max only at 8 MHz; the 16 MHz typical comes from the curve. The old
  14 mA was the 8 MHz maximum remembered as a 16 MHz figure.
- **Evidence:** [[ATmega2560]]; `src/quirket/parts/microchip.py`; reconstructed board rerun
  [[Run 20261201-m2-gate-2]] (traffic 283.9 -> 291.7 mA, still within the gate).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** 2026-12-01 "VCC draws a constant 14 mA" (now in History)

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | Behavioral ATmega2560, constant 14 mA ICC, pin numbers from memory | datasheet 2549Q read: 16 MHz typ is about 20 mA, USART modules add 0.44 mA each; pins confirmed | Claude, confirmed: no |
