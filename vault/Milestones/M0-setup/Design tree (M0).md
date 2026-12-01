# Design tree (M0)

```
Solver core
├── [rejected] A. Own fixed-step explicit        unstable on stiff nets; OK for pure digital
├── [ADOPTED]  B. Own MNA, implicit, variable step   Sam, 2026-12-01
├── [rejected] C. Wrap ngspice as the engine     kept as the test reference instead
└── [rejected] D. Build on PathSim               signal-flow, no Kirchhoff nets; borrow ideas

Pin API
└── [open]     v0.1 sketch                       waiting on Sam's review
```

Branch notes: [[Solver A - fixed-step explicit]], [[Solver B - own MNA implicit]],
[[Solver C - wrap ngspice]], [[Solver D - build on PathSim]].
