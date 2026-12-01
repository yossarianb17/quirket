---
area: tooling
learned: 2026-12-01
milestone: M2-board
---
# Threaded BLAS stalls small solves

## What happened
The 8-channel board (119 unknowns, dense solves) took over 5 minutes for 40 us while other
runs used the CPU; with `OPENBLAS_NUM_THREADS=1` the same run took 0.6 s.

## Why it matters elsewhere
The engine does tens of thousands of tiny solves; threaded BLAS only adds contention, worst
when background batches run in parallel.

## Do this
- `import quirket` sets single-thread BLAS if the user hasn't; import it before numpy.
- When a run is unexpectedly slow, check BLAS threads before profiling the engine.

## Evidence
- `src/quirket/__init__.py`.
