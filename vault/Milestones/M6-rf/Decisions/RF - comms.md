# Decisions: RF / comms (stage E)

## 2026-12-02: BER tables per band and leakage matrices as library tools

- **What:** `ber_table(bands, rates)`: per band (edges, a function giving the path's
  two-port, noise figure) and symbol rate, carriers at the centre and both edges with the
  signal just inside, semi-analytic Eb/N0 at a target BER split into filtering (ISI) and noise
  figure; `unknown_data` when S21 is unknown on the grid. `Envelope.leakage(states, signals)`:
  |S21| per RF state and test tone, unknown entries NaN. Example `band_select_ber.py`.
- **Why:** Sam: the app is the goal and boards are examples. These were hand-written in a
  private board script; as tools they apply to any switched front end.
- **Evidence:** E7, E8 in [[Run 20261202-m6e2-checks]]; `tests/test_comms.py`.
- **Who decided:** Sam set the direction ("the goal is a generally applicable app"); the
  tools: Claude, confirmed: no.
- **Supersedes:** none

## 2026-12-01: E1, BER through a linear channel from the board's frequency response

- **What:**
  - *Package* `quirket.comms`. Bit patterns (random, ITU PRBS 7 to 31). BPSK and Gray QPSK,
    RRC shaping (unit energy). `Channel`: S21 of a path (any `Network` or snapshot) filters
    complex baseband around a carrier in the frequency domain, bulk delay removed before
    interpolation, edge value held outside the grid. `Switched`: a channel per RF state,
    quasi-static, following the envelope's state timeline.
  - *Noise.* Referred to the link input: N0 = k (T_source + (F - 1) T0), T_source = 290 K.
    F from a Friis `cascade` of (available gain, NF) stages; a passive network's NF is its
    loss (1 / G_av). The noise is added at the input and filtered with the signal.
  - *Receiver.* Reference receiver of a test set: matched RRC, timing (fractional, Hann-sinc
    interpolation, golden-section on the correlation) and complex gain from the known
    symbols, no equaliser. What is left is the board's noise figure and the intersymbol
    interference from its ripple and group delay.
  - *BER.* Monte Carlo (errors counted to a minimum) and semi-analytic (each bit's
    noise-free margin m, P = Q(m / sigma), sigma from the noise through H and the matched
    filter, computed in the frequency domain). Eb/N0 axis: at the antenna, N0 = k 290 K.
  - *Viewer.* `save(..., series={name: (t, y, unit)})` stores signals computed after a run;
    the viewer lists them as `bb:name` rows under "Baseband" on the shared timeline.
- **Why:**
  - Sam asked for bit-error tests through the LNA board and band selector now. A linear
    front end's ISI comes from H(f) over the signal band, which the stage A solver already
    gives at any frequency, so E1 does not wait for B3 (envelope dynamics) or C (compression).
  - Semi-analytic reaches BER 1e-9 in seconds; Monte Carlo checks it where errors can be
    counted. Data-aided sync isolates the board from a particular receiver design.
  - An impulse-response noise estimate missed the long sinc tails of a fractional delay
    (S-band chain: 1.22 vs 1.00); the frequency-domain estimate matches Monte Carlo.
    Whole-sample timing cost up to 23 dB EVM at half a sample; fractional timing fixed it.
- **Limits:** linear only (no compression, AM/PM or limiter action: stage C); no phase
  noise; no real carrier or timing loops; Gaussian noise only; quasi-static between
  switch states (ringing across a state change is not carried over: B3).
- **Evidence:** [[Run 20261201-m6e1-checks]]; `tests/test_comms.py`; `examples/comms_ber.py`.
  The LNA + band selector front-end run stays in private project files (board data).
- **Who decided:** Sam asked for it ("can we work towards bit error style tests now? I am
  interested in seeing a representative test through both the LNA and band-selector board as
  an RF front end"). Waveform, receiver and noise referral: Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
