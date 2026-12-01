---
area: numerics
learned: 2026-12-01
milestone: M1-RS422-channel
---
# Floating common mode stalls the step control

## What happened
The segmented lossy cable joins lossless differential sections. Those sections carry no common
mode, so the inner nodes' common-mode voltage was held only by gmin (1e-12 S). The error
estimate saw noise there, shrank the step to 1e-23 s and the run stalled; with a near-floating
dielectric ladder it diverged.

## Why it matters elsewhere
Any balanced two-port (transformers, differential S-parameter blocks in phase 3) leaves
common mode undefined in the same way.

## Do this
- Give every node a real DC path to ground (a leak far above the circuit's impedances).
- When a run stalls at tiny steps, print the node with the largest error estimate first.

## Evidence
- `src/quirket/bridges/cable.py` (`r_cm`); M1 decision [[Bridges - cable]].
