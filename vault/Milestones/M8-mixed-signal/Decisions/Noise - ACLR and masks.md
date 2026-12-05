# Decisions: Noise / ACLR and spectral masks

## 2026-12-05: Spectra, ACLR and emission masks as checks a project test makes

- **What:** `quirket.spectrum`: `spectrum(x, ...)` from a Waveform (resampled to an even step),
  a complex envelope with its times and carrier, or samples at `fs`; Welch, Blackman-Harris by
  default, `rbw` sets the segment length; PSD in W/Hz into `z`. `Spectrum.band_power` counts
  bins by the part inside the band (Parseval holds); `in_bandwidth(bw)` reads like an
  analyser (at the spectrum's own rbw, PSD x rbw). `aclr(spec, carrier, channel_bw, offsets,
  adjacent_bw, limit_dbc)` -> `ACLRReport`; `mask(spec, points, carrier, ref="dbc"|"dbm",
  channel_bw, rbw, symmetric)` -> `MaskReport` (worst margin, violations per contiguous run).
  `Test.report(name, report)` turns any check report into numbers, a table, curves and one
  check; `TimingReport` and `PDNReport` gained the same interface.
- **Why:** Gap 6 of [[M8-mixed-signal]]: a transmitter or a clocked board passes or fails on
  emissions, and the run already holds the waveforms. Spectra are computed after the run
  (any transient or envelope), not as a new solver feature.
- **Evidence:** `tests/test_spectrum.py`: Parseval 1e-3; tone power 1e-3; two-tone through a
  cubic against the closed form of its third-order products, 0.02 dB stated; complex envelope
  sides; mask verdicts and margins (0.02 dB with a flat-top window); a diode clipper with a
  two-tone source run in Quirket and ngspice 42, ACLR at 0.4 and 0.8 MHz within 0.2 dB stated,
  0.06 dB seen.
- **Not yet:** standard-specific masks shipped with Quirket (a project gives its own points),
  EVM of a modulated transmitter from a transient (comms has EVM for links), spurious search
  by RBW sweep.
- **Who decided:** Sam asked for the gap closed; design Claude, confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
