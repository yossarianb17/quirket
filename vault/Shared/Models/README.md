# Part models

One note per catalog part: datasheet title and revision, parameters taken from it (with the
page or figure), the block class that implements it, and validation status.

- [[AM26C31]]: RS-422 driver (M1)
- [[AM26C32]]: RS-422 receiver (M1)
- [[Cable 24AWG 120 ohm]]: twisted pair (M1, assumption)
- [[ATmega2560]]: MCU, behavioral (M2)
- [[LTST-C191KGKT]]: green LED, diode fit (M3, rev C)
- [[Wound coils]]: air-cored and toroid coils from their winding (M7)
- [[Si5351A]]: I2C clock generator, outputs as RF harmonics (M7)
- [[ATmega328P]]: MCU, behavioural, TWI (M7)
- [[AP1117]]: LDO regulator (M7)
- [[SN74AC74]]: dual D flip-flop, timing at its supply (M7)
- [[SN74CBT3253]]: dual 1-of-4 FET multiplexer (M7)
- [[AD8226]]: instrumentation amplifier (M7)
- [[AP2120]]: LDO regulator (M7)
- [[GALI-39]]: MMIC gain block, linear with DC bias (M7)
- [[Discrete transistors]]: MMBT3904/3906, 2SC3357, BSS138, Si2369DS on SPICE-level elements (M7)
- [[I2C peripherals]]: PCA9554A, MCP4725, 24CW640 (M7)
- [[AS169-73]]: SPDT GaAs switch (M7)
- [[Logic and regulators]]: SN74LVC1G00, NCP1117, MC78M08, ME6211 (M7)
- [[Crystals]]: BVD crystal and two-pole crystal filter (M7)
- [[Ferrite cores]]: Fair-Rite 43 and 67 permeability curves on wound parts (M7)
- [[Audio and op-amps]]: op-amp macro, LMC6482, LM380, DG449 (M7)
- [[ADE-1]]: diode-ring mixer, fitted to its conversion loss (M7)
- [[Generic power entry and protection]]: LDO, TVS and ESD part types with typ / low / high corners (2026-12-05)
- [[Characterization flow]]: how to choose a model, record its confidence and characterize a board (M7)
