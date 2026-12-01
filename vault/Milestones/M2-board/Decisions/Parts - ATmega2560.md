# Decisions: parts / ATmega2560

## 2026-12-01: Behavioral ATmega2560 at its pins; USART per datasheet, firmware in Python

- **What:** No CPU emulation. VCC draws a constant 14 mA; USART0-3 use baud = f/(16(UBRR+1))
  or f/(8(UBRR+1)) with U2X, start-bit detection on the sample clock and a 3-sample majority
  vote at the bit centre; 115.2 kbit/s at 16 MHz uses U2X = 1 (UBRR 16, +2.1 %). Soft UARTs
  on port K have ideal timing. Firmware is an async Python function.
- **Why:** The gate needs pin traffic and supply current, not instructions. U2X = 1 is the
  usual choice at 115.2k on 16 MHz (-3.5 % with U2X = 0).
- **Evidence:** [[ATmega2560]]; `src/quirket/parts/microchip.py`.
- **Who decided:** Claude, confirmed: no. ICC and pin numbers are from memory: the datasheet
  hosts refused this container, so they are unverified.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
