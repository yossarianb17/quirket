# Decisions: RF / envelope

## 2026-12-01: several carriers, each solved on its own

- **What:**
  - `RFSource(f=...)` takes one carrier or a list of tones. The envelope solves the RF
    network once per distinct carrier; at each carrier only the sources that carry it drive.
    Node envelopes are kept per carrier (`Envelope.xc`, carrier x time x net).
  - `phasor`, `v`, `phase`, `dbm` and `gain_db` take `f=` (Hz); it may be left out only when
    there is one carrier. `demodulate` sums every carrier. `snapshot` default grid spans
    0.5 x lowest to 1.5 x highest carrier.
  - S-parameter blocks cache S per frequency (`SParamElement`, `SPnT`, `RFAmp`): an envelope
    revisits the same carriers at every state, and the snapshot grids repeat.
  - Saved runs hold every carrier (`rf_x` gains a carrier axis, `rf_carriers`); older
    single-carrier files still load.
- **Why:**
  - A band-select board is shown best with one test tone per band, run through the band
    steps together: each tone shows its own path opening and the others being rejected.
  - The RF side is linear, so per-carrier solves are exact superposition; no cross terms.
  - Without the cache a four-band board took about 22k AC solves, each re-interpolating
    every Touchstone file; with it the private SP4T run takes about 2 minutes.
- **Evidence:** check B6 in [[Run 20261201-m6b3-checks]] (four carriers at once vs four
  single-carrier runs, worst 0 at tolerance 1e-12); B1 to B5 still pass in the same run;
  `tests/test_rf_envelope.py`.
- **Who decided:** Claude, to meet Sam's request to see the band selector board filter "all 4
  bands"; confirmed: no.
- **Supersedes:** the "one carrier per circuit" limit of the entry below (see History).

## 2026-12-01: quasi-static circuit envelope after the transient, RF domain by pin and passives

- **What:**
  - *Domain.* A new pin kind `RF`. RF nets are the nets of RF pins plus every net joined to
    them through R, L, C or lines. An element on RF nets only goes to the RF side; one off
    them goes to the transient; an element across both, or a source, driver or junction on
    an RF net, is an error (bias tees later). Digital pins on an RF net are an error.
  - *Solve.* `Circuit.run` runs the transient without the RF side. Then, at `rf_points`
    uniform times plus every RF state change (switch edges and transition points, supply
    ramps, source PWL corners), each block with `rf_update(t, probe)` reads its controls from
    the transient (digital levels, recorded voltages) and sets its S. The RF network is solved
    with `Engine.ac` at the carrier. One solve per distinct state set gives the response to a
    unit drive at every source; each sample is that times the source phasors.
  - *Results.* `Result.rf`: `phasor`, `v`, `phase`, `dbm`, `available_dbm`, `gain_db`,
    `demodulate`, and `snapshot(t, freqs)` (S of the network with the states at t; ports
    default to the source and load blocks).
  - *Blocks.* `RFSource` (carrier, available power PWL in dBm, sqrt(P) linear between
    points). `RFLoad`. `SPnT` (logic controls, truth table, flat il / iso / rl or per-state
    Networks, linear S blend over `t_switch` from the control edge). Passive by construction:
    on-path reflections in quadrature with transmission; isolation and off-port reflections
    scaled down only if the largest singular value would exceed 1 (the first version put
    all entries in phase, which gave S11 of +0.9 dB on an off-band filter). `RFAmp` (S from data,
    S21 blended from `s21_off_db` to on between `v_off` and `v_on` of its supply; supply
    draws `idd` at `v_on` as a resistor).
  - *Limits.* One carrier per circuit (lifted, see above). Gmin 1e-12 S on RF nodes.
- **Why:**
  - Quasi-static first: it answers the board questions asked so far (which path is on, gain
    and match over time, power-up and band-change timing) with the stage A solver unchanged.
  - Envelope dynamics (B3) need fitted models of every RF block.
  - The RF side never feeds back into the transient yet, so solving it after the transient
    is exact for B1 and keeps the transient engine unchanged.
- **Evidence:** [[Run 20261201-m6b1-checks-2]] (B1 within 1.7e-4 of demodulated ngspice in
  steady state; band-pass settles 6 ns after a step that B1 shows as instant, group delay
  2.6 ns); `examples/rf_front_end_envelope.py`; `tests/test_rf_envelope.py`.
- **Who decided:** Sam chose the envelope ("lets get option A going"). Rules, block models and
  quasi-static first: Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | one carrier per circuit | a band-select board needs one tone per band in one run | Claude, confirmed: no |
