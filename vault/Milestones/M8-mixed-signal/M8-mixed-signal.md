---
milestone: M8-mixed-signal
phase: engine gaps for mixed-signal boards
status: in progress
release_of_record: none yet
---
# M8-mixed-signal

> Summary, 3.5 KB max. Detail: [[Engine - digital scale]].

## Goal
Close the engine gaps that keep Quirket from characterizing a mixed-signal board as one
design: analog inputs into ADCs, Ethernet into an FPGA, recording to onboard memory, an RF TX
front end. The board is a target shape, not a board in the repo; every feature is general.

## Requirements (Sam's words, dated)
- 2026-12-04: "use the remaining usage we have this week to start tackling those big engine
  gaps that would make that board possible."
- 2026-12-05: "start a pr on the features for bullet two" (gaps K-N below).

## Gaps, ranked (gap assessment, confirmed: no)
1. Digital scale and multirate: logic events stop the analog solve; transaction level.
2. FPGA HDL co-simulation behind digital pins, I/O bank drivers.
3. Protocol stimulus and decoder registry (Ethernet, RGMII, SPI/QSPI, memory).
4. SI for fast interfaces: lossy lines, IBIS, setup/hold, eyes.
5. PDN / power integrity.
6. Circuit noise, phase noise and jitter, ACLR and masks.
7. Generic ADC/DAC part types.
Envelope (Lefty): LU ~70 % of its time; one carrier per run; quasi-static in slow time.

## Design today
- Logic-only events skip the analog step ([[Engine - digital scale]]); `Bus` pins carry
  whole transfers, transactors bridge to pins.
- Generic ADC/DAC, LDO, TVS, ESD types ([[Parts - converters]]).
- Protocol registry: transactor, monitor, decoder, bench drive ([[Digital - protocols]]).
- Noise analysis ([[Engine - noise]]), matches ngspice `.noise`.
- Setup/hold and eye-mask checks ([[SI - timing checks]]).
- FPGA/CPLD parts run their HDL through Verilator, ports as pins, streams on Bus pins
  ([[Digital - HDL co-simulation]]).
- PDN impedance vs target ([[PDN - impedance]]).
- Lossy lines in the transient ([[SI - lossy lines]]).
- IBIS buffer import ([[SI - IBIS buffers]]), matches ngspice.
- [[Noise - phase noise and jitter]], [[Noise - ACLR and masks]], [[SI - coupled lines]],
  [[PDN - plane cavity]].
- Parts need their supply, benches set supplies, RFAmp draw at its VDD
  ([[Parts - supply behaviour]]).

## Stages and gates (proposed, confirmed: no)
| Stage | Scope | Gate (reference, tolerance) | Status |
|---|---|---|---|
| A | Digital lookahead: logic-only events skip the analog solve | landing engine and scipy, [[Run 20261204-m8a-checks]] | done |
| B | Transaction-level buses | `tests/test_transactions.py` | done |
| C | Generic ADC/DAC | ideal-converter formulas, `tests/test_converters.py` | done |
| D | Protocol registry, memory | round trips, UartRx, CRC check value | done |
| E | Noise analysis | closed forms 1 %; ngspice `.noise` 0.5 % | done |
| F | Setup/hold, eye masks | exact on traces; RGMII analog run | done (tests) |
| G | HDL co-simulation (Verilator) | Icarus Verilog, 1 ps, [[Run 20261204-m8-hdl]] | done |
| H | PDN impedance | closed form 1e-6, ngspice AC 1e-4 | done |
| I | IBIS buffers | table load line 10 uV; [Ramp] dt 0.5 %; ngspice 5 mV | done (tests) |
| J | Lossy lines in transient | exact two-port 1 %; ngspice 0.5 mV | done (tests) |
| K | Phase noise, jitter | closed forms; jittered ADC 1 dB | done (tests) |
| L | ACLR, masks | closed form 0.02 dB; ngspice 0.2 dB | done (tests) |
| M | Coupled lines | exact MTL 1-10 mV; ngspice CPL | done (tests) |
| N | Plane cavity | modes 0.5 %; ngspice AC 1e-4 | done (tests) |
| O | Supply behaviour | by hand 1 ps / 1e-6; IVLoad ngspice 1 mV | done (tests) |
