---
milestone: M7-app
topic: opening a saved run in the viewer
confirmed: no
---
# App - saved runs

## 2026-12-03: a copied run keeps its board; runs open on what changes; blocks report signals

- **What:** Sam asked why a run made on another computer opened without its board, and said
  "let's push the fixes".
  - **Board:** a run records full paths. The viewer now looks for the PCB at the same place
    relative to the project folder the run is in now (the nearest folder above it that holds
    the project file), then at the recorded path. If neither has it, the page says which file
    is missing. Systems of boards work the same way (`viewer.session.find_pcb`).
  - **Opening signals:** RF rows that never carry power (all below -200 dBm) are left out and
    the six strongest shown. Control signals that change open with or without a PCB.
  - **Frequency:** `Block.extra_signals(stop)` lets any block report signals after a run. They
    are saved as `bb:` rows. The Si5351A reports each output's offset from every listed tone.
    Settings held under 1 ms (dividers rewritten byte by byte) are skipped.
- **Limits:** runs saved earlier have no frequency rows. The frequency line carries on while
  the output is off; the power row shows that it is off.
