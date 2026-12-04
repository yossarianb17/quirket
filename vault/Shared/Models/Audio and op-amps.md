# Op-amps, LM380, DG449

| Part | Block | Source | Figures used |
|---|---|---|---|
| op-amp (generic) | `quirket.parts.opamp.OpAmp`, `DualOpAmp` | user | a0, gbw, swing, r_out, i_q: one-pole macro on the `amplifier` element, clamped to the rails less the swing |
| LMC6482 | `quirket.parts.ti.LMC6482` | TI SNOS674J (Sept 2024) | GBW 1.5 MHz, AV 75 V/mV (sinking, 2 kohm, the lower), swing 0.1 V, IS 0.65 mA per amp |
| LM380 | `quirket.parts.ti.LM380` | TI SNAS546C (Apr 2013) | gain 50 (40-60), ZIN 150 kohm, BW 100 kHz, output at V+/2 (9 V at 18 V), headroom 2 V (14 Vpp at 18 V), IQ 7 mA |
| DG449 | `quirket.parts.vishay.DG449` | Vishay 73897 Rev B (24-Jan-11) | pinout, IN 0 = COM-NC on, Ron 67 ohm (12 V single, typ), ton 133 / toff 58 ns, Coff 8 pF, Ccom 18 pF, VINH 2.4 / VINL 0.8 |

**Limits (confirmed: no):** op-amp has no slew limit, input offset, noise or second pole;
LM380 has no thermal limit, no supply-ripple path and its bypass pin is open; DG449's Ron is
one value (no signal-voltage dependence) and charge injection is not modelled. Confidence:
datasheet typical.

**Validation:** `tests/test_part_types.py`: LMC6482 inverting gain 10 to 0.2 % and closed-loop
bandwidth GBW/11 to 5 %; LM380 output 9.0 V at 18 V and gain 50; DG449 truth table and Ron.
