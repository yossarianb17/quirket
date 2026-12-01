# KiCad 9 files need kicad-cli 9

- **Seen:** 2026-12-01, M3, rev C is a KiCad 9.0.3 project; Ubuntu 24.04's apt KiCad is 7.0.
- **What happens:** kicad-cli 7 cannot open KiCad 9 schematics or boards, so `read_project()` on
  the `.kicad_pro` fails, and Gerbers cannot be regenerated here.
- **Do:** commit the design's own netlist export (`build/*.net`) and point `quirket.toml` at it,
  or install KiCad 9 (`ppa:kicad/kicad-9.0-releases`) where kicad-cli must run. Quirket's own
  `.kicad_pcb` reader handles the KiCad 9 board format (version 20241229).
- **Applies to:** any milestone that imports a board made with a newer KiCad than the runner has.
