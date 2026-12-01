# Existing tools, re-checked 2026-12-01

Phase 0 re-check of the scope doc's tool table against current releases. Versions from PyPI,
SourceForge and project sites on 2026-12-01. Conclusion: **the gap still stands**, with one
change worth knowing: PathSim now has an RF add-on, and remains the closest Python neighbour.

| Tool | Latest seen | Change since the scope doc | Use here |
|---|---|---|---|
| ngspice | 47 (SourceForge) | Current; Verilog-A via OSDI/OpenVAF | Reference oracle in tests |
| PySpice | 1.5 (2021-05) | **Unmaintained**; last release 2021 | Do not use |
| InSpice (PySpice fork) | 1.7.0.7 (2026-09), GPL-3.0, Python >= 3.12 | Active successor to PySpice | Driver for ngspice in reference tests |
| Xyce | 7.10 (newest release notes found) | No change in role | Optional second reference |
| PathSim | 0.32.1 (2026-11), MIT | Active, frequent releases; stiff solvers (BDF, ESDIRK), events | Ideas for scheduler/events |
| pathsim-rf | 0.2.1 (2026-11), MIT | **New.** RFNetwork from Touchstone via vector fitting, lossy TL, amplifier with IP3, mixer, SPICE netlist to linear DAE | Read its vector-fit + passivity code before phase 3; still signal-flow, linear netlists only |
| bdsim | 1.5.0 (2026-11), MIT | Active | Ideas only |
| cocotb | 2.1.0 (2026-08) | 2.x line | Pattern for digital kernel; later HDL bridge |
| Amaranth | 0.5.10 (2026-09), BSD-2 | | Digital only |
| MyHDL | 0.11.52 (2026-09), LGPL | | Digital only |
| scikit-rf | 2.2.0 (2026-10) | 2.x line | Touchstone I/O, vector fitting (phase 3) |
| PyBERT | PyPI copy is stale (0.0.2, 2022); real releases on GitHub/conda | | Channel-sim ideas; eye diagram reference |
| PyIBIS-AMI | 10.1.0 (2026-11), Python 3.10 to 3.13 | Active | IBIS parsing for phase 4 |
| VACASK | open source, Verilog-A device library via OpenVAF | **New to the table** | Possible third reference; not Python-native |
| Lcapy | 1.26 (2025-09) | | Symbolic linear analysis; handy for checking small nets |
| ahkab | 0.18 (2015) | Dead | No |
| PyLTSpice / spicelib | 6.0.1 / 1.6.4 (2026) | Active | LTspice automation; not needed |
| SKiDL | 3.0.0 (2026-10) | Active | Netlists in Python; maybe for KiCad interop ideas |

## What this changes
- Reference tests use **InSpice**, not PySpice. pyproject's `reference` extra already says so.
  InSpice needs Python 3.12+; the package itself stays at 3.11+.
- PathSim + pathsim-rf covers "S-parameter block in a Python transient" for signal-flow
  systems. It still has no conserving electrical nets or bidirectional pins, so it cannot model
  a driver loaded by its line. Our gap: pin-level blocks on Kirchhoff nets, mixed with digital
  and RF on one timeline.

## Not re-checked
- Commercial tools (ADS, Simulink/Simscape, SystemC-AMS); roles unchanged.
- GitHub release pages were not reachable from this session; Xyce and PyBERT versions are from
  their sites and search results.
