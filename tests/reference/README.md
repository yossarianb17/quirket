# Reference benches

Each bench here builds the same circuit twice, once in Quirket and once as a SPICE netlist run
through ngspice (via InSpice), and compares the waveforms against a stated tolerance.
Mark them `@pytest.mark.reference`; they skip when ngspice is not installed.

The first benches arrive in phase 1 (M1-RS422-channel). Gate: within 1 % in voltage and
50 ps in edge time.
