# ADE-1: diode-ring mixer

- **Block:** `quirket.parts.minicircuits.ADE1` (library `ADE-1`, `ADE-1+`).
- **Source:** Mini-Circuits ADE-1 datasheet: pins 1 GND, 2 IF, 3 RF, 4 not used, 5 GND, 6 LO;
  typical conversion loss at LO +7 dBm, IF 30 MHz (the table in
  `validation/benches/fit_ade1.py`). Diodes: Broadcom HSMS-282x SPICE card (AV02-0533EN,
  14 Apr 2010) as a stand-in for Mini-Circuits' unpublished quad.
- **Model:** a physical double-balanced ring: LO and RF 1:1:1 transformers (ideal windings
  plus a magnetising inductance `l_mag`) and four junction diodes with charge. Conversion,
  LO drive dependence, harmonics and compression come from the circuit, not from a table.
- **Fitted:** diode `RS` and `l_mag` against the conversion-loss table by
  `validation/benches/fit_ade1.py`. Confidence: fitted to datasheet typical.

**Limits (confirmed: no):** no transformer loss or interwinding capacitance, so isolation
figures are optimistic; the diode quad is a stand-in, so IP3 and compression are estimates.

**Validation:** `tests/test_part_types.py::test_ade1_ring_matches_the_published_conversion_loss` (slow): conversion loss
against the datasheet table within 0.3 dB. Fit (2026-12-04): RS 17.0 ohm, l_mag 22.7 uH;
model against data 0.5-40 MHz: +0.04, -0.25, -0.15, -0.05, +0.05, -0.02, +0.11 dB.
