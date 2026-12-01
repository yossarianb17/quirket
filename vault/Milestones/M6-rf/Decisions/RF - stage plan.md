# Decisions: RF / stage plan

## 2026-12-01: start the RF bridge now as M6, in four gated stages, frequency domain first

- **What:** The RF bridge becomes milestone M6-rf and starts now, before M5 (layout-aware
  simulation), which keeps its number and place. Stages, each with its own validation gate:
  A frequency domain (networks, Touchstone, AC / S-parameter analysis, line models);
  B the same blocks in transient (vector fitting with passivity enforcement, lossy-line
  convolution); C nonlinear RF blocks on the shared timeline; D microstrip from PCB geometry,
  joined with M5. Stage A is one pull request.
- **Why:** Sam asked to get microwave moving alongside the other work. Frequency domain first
  because every later stage is checked against it (stage B's transient is validated against
  the stage A response of the same network), and it has exact references (scikit-rf, ngspice
  .ac, closed forms). Keeping M5's number avoids rewriting the roadmap entries that cite it.
- **Evidence:** Sam's message of 2026-12-01; [[Roadmap - priorities after M2]];
  [[Existing tools (2026-12)]] (scikit-rf for reference, pathsim-rf to read before stage B).
- **Who decided:** Sam ("let's get a thread moving on microwave too"); milestone number,
  stage split and order: Claude, confirmed: no
- **Supersedes:** none

## History
| date | decision | replaced because | who |
|---|---|---|---|
