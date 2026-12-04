# Decisions: RF / harmonic balance and the device-level envelope

## 2026-12-04: the envelope keeps its factorisation from step to step (chord Newton)

- **What:** `HarmonicBalance.envelope(..., reuse=True)` (the default) passes `reuse` to
  `_newton`: the last LU of the (L + J) matrix is kept across iterations and slow steps while
  it still converges (the residual is always the true one); refactored when an iteration fails
  to halve the update or a step's a0 changes; a chord iteration is accepted only when the
  update and the estimated remaining error, ratio x rho / (1 - rho), are both inside the Newton
  tolerance. A step that fails falls back to full Newton before it is shortened. `steady()`
  stays full Newton; `reuse=False` restores the old behaviour.
- **Why:** profiled on a 709-unknown, K 5 board envelope (3 ms, 157 steps), `splu` was 41 % of
  the run (387 factorisations of a 7.8k system); the Python device stamps (`_nonlinear`) the
  other half. Consecutive slow steps change little. General: no board or circuit specifics.
- **Evidence:** board: factorisations 351 to 56, Newton iterations 351 to 463, wall 17.0 s to
  11.9 s (1.4x incl. load) on one core; samples agree with full Newton within 3.7 mV
  (1.5x reltol at one start-up step), 0.3 mV at the end. `tests/test_harmonic_balance.py::
  test_envelope_reusing_the_factorisation_matches_full_newton`: detector and MMBT3904 stage
  through amplitude ramps, harmonics 0 and 1 within 1e-4 of full Newton (whose envelope is
  checked against ngspice above), at least 2x fewer factorisations.
- **Limits:** the Python stamps are now most of a step (next: batched device evaluation);
  a 1 us ramp into clipping defeats full Newton at one-period steps too (unchanged).
- **Who decided:** Sam ("2 do it", on reusing the factorisation); the details Claude,
  confirmed: no.
- **Supersedes:** none

## 2026-12-04: time-sample harmonic balance on the transient engine, and an envelope over it

- **What:** `quirket.core.hb`. Every unknown at N = 2K + 1 samples over one carrier period;
  the transient engine's own stamps (static G and C, `stamp_nl`, `stamp_q`, `stamp_tv` held
  over the period) with the fast derivative spectral (circulant D); lines and S-parameter
  blocks by `stamp_ac` at each harmonic. Newton over all samples, per-sample junction state,
  one step of iterative refinement per solve, source stepping for the steady state.
  `Circuit.harmonic_balance(f0, K).steady()`; `.envelope(stop, step)` steps slow time in whole
  carrier periods (BDF2 or BE on C x + q), halving to a quarter on a failed step, the logic
  run between steps, watches on harmonic 0. Benches: `[bench.X.envelope] f0, harmonics, step,
  method`; `Board.carrier(net, k)`. `settle_logic` (a run / bench setting, off by default)
  starts a run from a DC point the logic agrees with.
- **Why:** an AGC loop on a transistor-level IF amplifier changes over 100 ms while its
  carrier is 12 MHz: a transient needs about 10^8 steps. The M6 envelope (B1, B3) is for RF
  blocks and runs one way (transient to RF); this one solves devices and couples both ways.
  Collocation keeps every device model unchanged (no frequency-domain device code).
- **Evidence:** `tests/test_harmonic_balance.py`: BAT54 detector steady state within 1 mV of an
  ngspice transient (2.9 V p-p); MMBT3904 stage clipping at both rails within 1 % of its 9.8 V
  swing (K 25); envelope through 0.5 / 2 / 1 V amplitude steps 1.2 mV rms, 8 mV max from
  ngspice over a 1 V swing (gear2, 5 periods a step; error falls with the step). On a 709-
  unknown board the envelope agreed with a transient run to a few mV over 2 ms.
- **Limits:** one carrier (an offset tone rides on the envelope); harmonics above K alias;
  frequency-domain elements quasi-static in slow time; events land on slow steps; dynamics
  faster than a few periods (a detector charging in one cycle) are not resolved.
- **Who decided:** Claude, from Sam's "Is 2 an intimidating enough dev that it's not worth just
  cracking at it now"; the design is confirmed: no.
- **Supersedes:** none

## 2026-12-04: batched device models, aliasing guard, carrier default, and --jobs cores

- **What:** (1) `quirket.core.batch`: diodes, BJTs, MOSFETs and JFETs run in harmonic balance
  as groups, every instance at every sample in one array call (numpy; CuPy with
  `QUIRKET_DEVICE=gpu`, or `auto` for batches over 200k values); other elements stay one at a
  time. (2) An envelope refuses a drive whose offset from the nearest kept harmonic, or a
  clock, exceeds 1 / (20 step). (3) The carrier defaults to the bench's strongest sine drive.
  (4) `quirket test` takes several tests and `--sweep NAME=V1,V2`, run as independent jobs on
  `--jobs N` cores (or `QUIRKET_JOBS`); default 1, `auto` = all cores but two; each worker's
  BLAS/OpenMP held to one thread; spawned workers, so the same on Windows and Linux.
- **Why:** Sam: make it any machine's cores and GPU, not Utility's; "It could be problematic to
  simply take every single core", so the core count is the user's. Aliasing: a tone off the
  carrier grid would rotate faster than the slow step resolves, silently wrong.
- **Evidence:** `tests/test_batch_devices.py` holds every batched model (both polarities,
  limiting on, optional terms on) to its scalar model at 1e-9 relative; the batched envelope
  equals the one-at-a-time envelope step for step (`tests/test_harmonic_balance.py`). On a
  709-unknown board bench, device stamps 4.4 s to 0.75 s per 1 ms of envelope; the sparse LU
  is now 70 % of the run, so the whole run gains about 1.2x. CLI sweep on 2 jobs tested.
- **Limits:** the GPU pays only for large batches; the LU (SuperLU, one thread) is not on the
  GPU. The carrier default judges strength at the source, not at the nonlinear part: set f0
  when a weaker drive dominates there. Parallel runs are whole tests or sweep points.
- **Who decided:** Claude, from Sam's three asks (refuse aliasing, vectorise, cores and GPU on
  any machine) and his note on the core count; confirmed: no.
- **Supersedes:** none

## 2026-12-04: a saved envelope run keeps its carrier harmonics

- **What:** `results.save` writes `Result.carrier` (an envelope run) as `carrier_t` and
  `carrier_x` (complex64 peak phasors on the envelope steps) with `info["carrier"]` (f0, K,
  the saved (net, k) columns): harmonic 1 of every recorded node, harmonics 2 to K where they
  reach 1 mV peak at some time. `SavedResult.carrier(net, k)` (amplitude, as `Board.carrier`)
  and `.carrier_phasor(net, k)`; a harmonic not kept raises KeyError saying why.
- **Why:** the Lefty AGC run (2026-12-04) printed an IF rise but the IF level per window was
  lost: `.qres` held harmonic 0 only. Every harmonic of every node would be K times the analog
  data, mostly numerical noise.
- **Evidence:** `tests/test_harmonic_balance.py::test_a_saved_envelope_run_keeps_its_carrier_
  harmonics` (phasors within 1e-6 of the live run). Lefty board, 3 ms: 478 nodes at h1, 8 nodes
  each at h2 to h5; 1.0 MB .qres for 158 steps.
- **Who decided:** Sam ("let's get those last two things done"); the format Claude,
  confirmed: no.
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
