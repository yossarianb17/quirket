# Discrete transistors

SPICE-level blocks on the core `BJT` (Gummel-Poon) and `MOSFET` (level 1) elements in
`quirket.core.devices`; part blocks in `quirket.parts.discretes`. Each takes `card = {NAME:
value}` overrides (a bench's `[bench.NAME.params.REF]`). Parameters the element does not
model (RBM, IRB, CJS, level-2+ terms) are refused by name, never ignored.

| Part | Block | Card source | Pins |
|---|---|---|---|
| MMBT3904 | `MMBT3904` | Fairchild 2N3904/MMBT3904 sheet, "Process 23" model; limits onsemi MMBT3904TT1/D Rev. 7 (Oct 2024) | SOT-23 1 B, 2 E, 3 C |
| MMBT3906 | `MMBT3906` | Fairchild 2N3906/MMBT3906 sheet (1997) model | SOT-23 1 B, 2 E, 3 C |
| 2SC3357 (NE85634) | `NE85634` | CEL NE856 series sheet (2005-06-28), "Q1" die model; figures Renesas PU10211EJ01V0DS (Jan 2003) | SOT-89 1 B, 2 C, 3 E (2SC3357 sheet Rev:2022A2) |
| BSS138 | `BSS138` | level-1 fit to onsemi BSS138L/D Rev. 2 (Sept 2023) typ points | SOT-23 1 G, 2 S, 3 D |
| Si2369DS | `SI2369DS` | level-1 fit to Vishay 62865 Rev. A (29-Jul-13) typ points | SOT-23 1 G, 2 S, 3 D |

**Fits.** BSS138: VTO 1.183 V, KP 0.444 A/V^2, RD 2.18 ohm from VGS(th) 1.25 V and RDS(on)
2.78 / 3.78 ohm at 5 / 2.75 V; it over-states ID(on) at VGS 10 V (about 2 A against 0.67 A
typ), so it holds to 0.2 A. Si2369DS: VTO -1.85 V is the middle of -1.2 to -2.5 V (no typical
value: flagged), KP 28.3 A/V^2, RD 19.7 mohm from RDS(on) at -10 and -4.5 V. Capacitances
from Ciss / Crss / Coss at one VDS, held constant. NE85634: RBM / IRB left out (RB held at its
low-current 4.16 ohm), SOT-89 package parasitics not given by CEL (left out).

**Not modelled:** temperature (XTI, EG, XTB accepted at 27 C), substrate, noise, the MOSFETs'
voltage-dependent capacitances.

**Validation:** `tests/test_devices.py` against ngspice running the same cards: CE bias within
1 mV, small-signal gain within 0.5 % (0.03 % seen) to 200 MHz, a saturating switch with stored
charge (tube 1 % of 5 V), a PNP follower (2 mV), an NMOS level shifter and a PMOS high-side
switch (1 % of the swing). Fourth trial board, 2SC3357 stages: 1.895 V base, 1.08 V emitter, 36 mA
against the schematic's 1.9 V / 1.2 V / 40 mA.
