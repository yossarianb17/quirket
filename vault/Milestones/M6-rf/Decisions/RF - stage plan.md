# Decisions: RF / stage plan

## 2026-12-01: add stage E, communication figures of merit (Eb/N0, BER) on the envelope

- **What:** After the envelope stages (B1 to B3), stage E carries modulated signals through the
  board: per-block thermal noise from noise figure, LO phase noise, modem blocks (bit source,
  BPSK / QPSK / QAM modulator, demodulator with timing and carrier recovery) and a BER versus
  Eb/N0 sweep, by Monte Carlo and by a semi-analytic mode for low BER. The aim is to see how the
  real board (filter ripple and group delay, compression, switch transients) moves BER away
  from the ideal curve.
- **Why:** Sam asked whether a discrete-time tool could give Eb/N0 and BER for communication
  boards. The envelope already samples the RF path on the shared timeline; complex baseband
  samples through it give the same figures without carrier-rate steps. Needs B3 (group delay)
  for intersymbol interference and stage C for compression.
- **Evidence:** Sam's messages of 2026-12-01 in the project chat.
- **Who decided:** Sam ("yes im interested in those capabilities"); placement after B and C,
  Monte Carlo plus semi-analytic: Claude, confirmed: no
- **Supersedes:** none

## 2026-12-01: stage B becomes the circuit envelope on the shared timeline, then frequency snapshots

- **What:** RF nets carry a complex envelope at a carrier, on the same timeline as the digital
  and analog parts (option A of the representation proposal). B1 is quasi-static: the transient
  runs without the RF nets, then the RF network is re-solved at the carrier at sample times with
  each stateful RF block (switch, amplifier) set from the transient (control levels, supply
  voltage). Snapshots give the S-parameters of any path at a cursor time. B2 is the viewer RF
  mode; B3 adds group delay (envelope dynamics); nonlinear blocks (compression, limiter) stay
  stage C. Full time-domain S-parameters (vector fitting, convolution) move to a later stage for
  signal integrity, where a carrier does not exist.
- **Why:** Front-end boards are switched and biased by digital and analog parts; what matters is
  RF gain, match and isolation over time (band-switch settling, power-up, drive levels), not
  carrier cycles. An envelope keeps time steps at the digital scale; full transient at GHz
  would need ps steps over µs runs. Alternatives: full transient first (old stage B), or
  frequency snapshots only (no time behaviour).
- **Evidence:** proposal and decision card in the RF thread (2026-12-01);
  [[Run 20261201-m6a-checks]] (the AC solve each envelope sample reuses).
- **Who decided:** Sam ("lets get option A going"); B1 / B2 / B3 split and quasi-static first:
  Claude, confirmed: no
- **Supersedes:** 2026-12-01 four gated stages, frequency domain first (stage B content only)

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | Start the RF bridge as M6 in four gated stages (A frequency domain, B transient S-parameters, C nonlinear, D PCB microstrip) | stage B changed to the circuit envelope; A, C, D unchanged | Sam (start), Claude (stages), confirmed: no |
