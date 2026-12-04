# App - outside board trial: summary

> Summary layer for [[App - outside board trial]] (over 15 KB): read that note by section.

Published open-source boards imported and tested against their own claims, so gaps are found
and fixed natively in Quirket (never per-board scripts). Boards and results stay in the
project files; only general features, part models and tests land in the repo.

| Trial | Board kind | What it added |
|---|---|---|
| 1 (2026-12-03) | HF band-pass filters | KiCad 4/5 PCBs, pin-named nets, `quirket test`, ngspice S-parameter reference, wound coils |
| 2 (2026-12-03) | Mixed-signal (I2C clock synth, MCU, regulator) | Si5351A, ATmega328P, AP1117, per-tone RF levels, ports replacing RF terminations, floating nets tied |
| 3 (2026-12-03) | Sampling mixer | Switch / Amplifier elements, sine drives, bench assembly options, SN74AC74 `late`, in-amps, Transformer |
| 4 (2026-12-04) | HF transceiver motherboard | BJT / MOSFET elements with charge, logic outputs into analog loads, I2C bench drive, DNI parts, ferrite transformers, linearising a run at a time |

Sections in the full note: the dated decisions above (What / Why / Evidence / Who), "A late
flip-flop input is unknown unless the user picks otherwise" (Sam approved), and "Open (found,
not fixed)" (same-layer-pour traces, Si5351 low drive, USB, generic LEDs, .kicad_sch reader,
tolerances, t = 0 operating point before logic settles, AS169 pin numbers, one-frequency
ferrite fits, unmodelled parts on the fourth board).

All decisions here are Claude's, confirmed: no, except where the entry quotes Sam.
