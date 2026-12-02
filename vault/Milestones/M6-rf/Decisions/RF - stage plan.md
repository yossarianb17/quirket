# Decisions: RF / stage plan

## 2026-12-02: stage D builds RF lines from M5's geometry (M5 / M6-D split)

- **What:** M5 owns geometry (`Stackup`, per-net `Segment` records), non-RF cross-sections
  and the transient circuit; M6-D reads those segments to build RF networks for any board
  (line sections, dispersion, discontinuities) and does not edit M5 files. Reference: openEMS.
- **Why:** M5 already extracts segments and field-solves cross-sections; D adds only the RF
  side, so one geometry source serves both.
- **Evidence:** split proposed in [[M5-layout]]; M5 stage D [[Run 20261202-m5d-checks]].
- **Who decided:** Sam (tapped "Approve split, start D" on "Start stage D with the proposed
  layout split (M5 geometry, M6-D RF lines)?").
- **Supersedes:** none

## 2026-12-02: order after E1: C1, then B3, E2, D

- **What:** C1 (amplifier compression and a limiter from datasheet numbers, BER through a chain
  with interferers, [[RF - nonlinear]]) first, then B3 (envelope dynamics), E2 (phase noise,
  real sync loops), D (microstrip from PCB geometry, coordinated with the layout work).
  Mixers stay in C, later.
- **Why:** the front-end BER study showed band leakage that only compression can turn into
  errors; B3, E2 and D do not change that answer.
- **Evidence:** [[Run 20261202-m6c1-checks-2]].
- **Who decided:** Sam ("lets queue all these tasks", approving this order as proposed);
  details: Claude, confirmed: no.
- **Supersedes:** none (refines the order below)

## 2026-12-01: stage E1 (linear BER) starts before B3 and C

- **What:** E1 now: BER vs Eb/N0 through linear channels taken from S21 over the signal band,
  noise from noise figure, quasi-static across switch states ([[RF - comms]]). The rest of E
  (compression, phase noise, real sync loops) stays after B3 and C.
- **Why:** Sam asked for bit-error tests through the LNA and band-selector boards now. ISI of
  a linear path needs only H(f), which stage A gives; B3 is needed only for ringing across a
  switch change and C for compression.
- **Evidence:** [[Run 20261201-m6e1-checks]].
- **Who decided:** Sam ("can we work towards bit error style tests now?"); E1 scope: Claude,
  confirmed: no.
- **Supersedes:** the order "E after B and C" of the entry below, for E1 only (see History).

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
| 2026-12-01 | stage E after B3 and C | linear BER needs only H(f); Sam asked for BER now | Claude, confirmed: no |
