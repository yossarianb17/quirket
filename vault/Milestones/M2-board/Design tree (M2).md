# Design tree (M2)

```
Board source
├── [adopted, flagged] Reconstructed netlist from design facts   tools/make_revC_netlist.py
└── [open] Real rev C KiCad export                              waiting on Sam

Channels 5-8 on a 4-USART MCU
├── [adopted, assumption] Soft UART on port K (PK0-3 TX, PK4-7 RX)
└── [open] External UART or other scheme                        unknown until the real board
```
