# Design review: rs422_uart rev C, Arduino Mega half shield (2026-11-27)

Scope: rev C against rev B (same circuit), the Arduino Mega 2560 R3 outline and Sam's three asks: half size over the GPIO side, all signals on that side's headers, and length-matched differential pairs. Evidence: `build/erc.rpt` (0 errors, 0 warnings), `build/drc.rpt` (0 violations, 0 unconnected, parity clean, all severities), `build/pair_skew.txt`, `checks/`.

**Verdict: ready to order.** Before using it, read findings 1 and 2. They are the same limits as rev B.

## The three asks

- **Half size:** 50.8 x 53.34 mm, exactly the Mega's right half. It plugs into the 2x18 (D22-D53, 5V, GND), D14-D21 and A8-A15 headers. Option 1, chosen by Sam on 2026-11-27, keeps the 3 hardware UARTs.
- **All signals on the GPIO side:** all 16 UART lines, DE, 5 V and GND come from those three headers. Nothing uses the left half of the Mega.
- **Length matching:** every TX and RX pair matched to 0.43 mm or better (15 of 16 at 0.00 mm). Before matching the skews were 0.4-6 mm, plus TX2 at 20.4 mm (the router took a long way round on one leg).

## Findings

| # | Severity | Finding | Disposition |
|---|---|---|---|
| 1 | Read before writing firmware | CH1-CH3 are on hardware Serial1-3. CH4-CH8 are software UARTs (TX D30-D38, RX on the pin-change pins A8-A12), and SoftwareSerial listens on one port at a time. | As rev B. For full-speed full duplex on all 8, add a UART expander (e.g. SC16IS752) in a later revision. |
| 2 | Check before use | Up to about 300 mA from the Mega's 5 V with all 8 TX pairs terminated. | Power the Mega from USB, 5 V, or a 7-9 V barrel supply (not 12 V). |
| 3 | Note | Length matching covers the routed copper. Some pairs have unequal via counts (at most 3 extra on one leg, TX2): at most about 5 mm or 33 ps of extra path, against a 31 ns bit at the AM26C31's 32 Mbit/s maximum. The drivers' own pulse skew is larger. | Accept. Matching to 0.5 mm is well beyond what RS422 needs. |
| 4 | Note | Density: to route 66 nets in half the area, In2 (the +5V plane) also carries about 230 mm of signal track, with the +5V pour filling around it. DRC confirms the +5V net is fully connected. The signals there run between the In1 GND plane and the 5 V pour, which is fine at these rates. | Accept. Noted on FAB_NOTES so the fab doesn't query it. |
| 5 | Note | The two Mega mounting holes on this half that sit under the parts, (66.04, 17.78) and (66.04, 45.72) in Mega coordinates, are not drilled. The two edge holes are. The headers hold the shield; don't fit standoffs at the two inner Mega holes. | Accept. |
| 6 | Note | The wire pads are smaller than rev B's (1.8 x 3.2 mm at 2.54 mm, gap 0.74 mm) to fit eight channels in one column. They suit 24-26 AWG; take care against solder bridges and tie cables down. | Accept. Go back to rev B pads or use terminal blocks if heavier wire is needed. |
| 7 | Note | Mega ICSP header pins sit under the middle of this shield; the underside there is GND pour under mask with tented vias. | Check the clearance with the header height used; add Kapton if they touch. |
| 8 | Note | As rev B: no isolation (common-mode range -7 to +7 V), bus ESD 2-3 kV HBM, 120 ohm termination and 1 k idle bias on every RX pair. | Unchanged. |

## Checked and fine

- Pinouts, enables, nets and Mega pin map: `checks/footprint_audit.md` and `build/audit_dump.txt`.
- Decoupling 100 nF at each IC's VCC pin (pin 16, beside each IC), 10 uF bulk next to the 2x18's 5 V pins.
- Fab: gerbers, drills, IPC-2581, BOM, XYRS, STEP, renders, stencil, assembly drawing and sheet.
