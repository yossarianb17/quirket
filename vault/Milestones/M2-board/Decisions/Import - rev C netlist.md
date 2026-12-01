# Decisions: import / rev C netlist

## 2026-12-01: Import KiCad export netlists; use a reconstructed rev C until the real one arrives

- **What:** `quirket.io.kicad` reads KiCad 6/7/8 export netlists (`.net`) and binds parts by
  rules (resistor, capacitor, ATmega2560, AM26C31, AM26C32; crystal and connectors flagged
  with a reason). The rev C files were not reachable (no earlier project link here), so
  `tools/make_revC_netlist.py` writes `boards/rs422_uart_revC/rs422_uart_revC_RECONSTRUCTED.net`
  from the scope doc facts plus these assumptions: channels 1-4 on USART0-3, channels 5-8 as
  soft UARTs (TX PK0-PK3, RX PK4-PK7); U2/U3 AM26C31 and U4/U5 AM26C32, enables tied active;
  per RX pair 120 ohm across and 1 k to +5V / GND; channel connector pins 1 TX+, 2 TX-, 3 RX+,
  4 RX-, 5 GND; 16 MHz crystal with 22 pF; 10 k reset pull-up; eight 100 nF and one 10 uF
  decoupling caps; no LEDs or other loads.
- **Why:** The coordinator's plan said to build from design facts and flag it if the files
  could not be reached. An ATmega2560 has 4 USARTs, so 8 channels need some other scheme.
- **Evidence:** `tools/make_revC_netlist.py`; mapping table in the M2 run.
- **Who decided:** Claude, confirmed: no. Every reconstructed fact needs Sam's real export.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
