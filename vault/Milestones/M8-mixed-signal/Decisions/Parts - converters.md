# Decisions: parts / data converters

## 2026-12-05: Generic LDO, TVS and ESD part types with typ / low / high corners

- **What:** `quirket.parts.generic.LDO`, `TVS`, `ESD`, in the part library as generic types
  (`[blocks] U3 = { part = "LDO", pins = {...}, params = {...} }`; `pins` maps the block's pins
  to the package and is refused for fixed catalog parts). Each states its spread with
  `corner` (typ / low / high) and `confidence = "corners"`; which figures each corner takes is
  in [[Generic power entry and protection]]. The `Regulator` element gains an EN input with
  hysteresis (high-impedance when off) and a current limit.
- **Why:** PCB team trial (2026-12-05): no models for the LDO, TVS and ESD parts, so the power
  entry and protected inputs of a private trial board were bypassed. Types rather than one
  catalog part each: any LDO, TVS or ESD part on any board maps from its data sheet figures.
- **Evidence:** `tests/test_generic_parts.py` (figures per corner at stated tolerances, a KiCad
  board mapping all three from `[blocks]`, a bench picking the corner).
- **Who decided:** Sam asked for the gap closed ("There are no models for the LDO, TVS or ESD
  parts"); the types and corners, Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-04: Generic ADC and DAC part types, transaction-level on the digital side

- **What:** `quirket.parts.converters.ADC` and `DAC`, filled from data sheet figures by a
  catalog part. ADC: samples AINP - AINN on each CLK rising edge (or at `fs`) after
  `t_aperture`, full scale from the VREF pin or `vref`, unipolar or bipolar, binary or two's
  complement, offset, gain error, input noise (rms LSB, seeded), INL bow, R and C at the input;
  each code goes out on a `Bus` pin as a "sample" transfer after `latency`. DAC: codes in on a
  `Bus` pin, loaded at once or on LDAC, VOUT between VREFH and VREFL behind `r_out`, slewing
  full scale in `t_settle`. New app part type "converter" ("Data converters (ADC, DAC)").
  Not modelled (stated in the module): sampling kickback, aperture jitter, DNL beyond the INL
  bow, glitches, output noise.
- **Why:** Gap 7 of [[M8-mixed-signal]]. A board with ADCs into an FPGA needs converters as
  types any part can be built on, and a sample stream that costs the analog solve nothing
  (transaction level, with the digital lookahead solving the input at each sample instant).
- **Evidence:** `src/quirket/parts/converters.py`, `tests/test_converters.py`: quantisation SNR
  within 1 dB of 6.02 N + 1.76 dB (8 and 12 bits), noise adding as rms within 1 dB, clocked
  reads within 1 uV of the source, DAC levels within 1 uV, output divider within 1e-5,
  slew within 2 ns, ADC to logic to DAC loop within the sample-and-hold step.
- **Who decided:** Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
