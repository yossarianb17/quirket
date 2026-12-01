# Design tree (M1)

```
Cable model
├── [adopted] Lossless, method of characteristics          gate cases
└── [adopted] Lossy: lossless sections + skin ladders       gate cases, eye sweep
    └── [rejected] dielectric R-C ladder                   negligible loss, made runs diverge

Driver / receiver models
├── [adopted] Hand-written from TI datasheets              SLLS103P, SLLS104M
└── [parked] IBIS import                                   phase 4
```
