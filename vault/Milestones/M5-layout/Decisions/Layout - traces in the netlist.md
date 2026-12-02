# Decisions: Layout / traces in the netlist

## 2026-12-02: routed signal traces become lumped RLC cells between per-pin nodes, off by default

- **What:** `quirket.layout.netlist`. A `[layout]` table in quirket.toml (`nets = [...]`, shell
  patterns, or `"all"`; `cell_delay`, default 50 ps; `z_tol`, default 0.05), or
  `quirket run --layout [NETS]`, turns it on; without either nothing changes. Each chosen net
  is split before parts are bound: every pin gets `NET@REF.PIN`. The net's copper graph is
  reduced to sections: overlapping copper (track in pad, via, zone island) is one node; a run of
  segments through plain junctions and vias is one section while Z0 stays within `z_tol` of its
  first segment. Each section becomes ceil(delay / `cell_delay`) cells of series R (DC) and L,
  shunt C to GND half at each end, from the stage B per-metre values. One pad keeps the bare net
  name (a pad of a part without blocks, such as a connector, else the first pin), so supplies,
  fixtures and probes that attach by name still work. Not modelled, with the reason in the
  report: nets with digital pins (levels, no voltage), nets with no analog pin, ground and
  supply nets (the power-net mesh, next). Track lying inside a pad counts as pad copper; copper
  pieces without a pad are left out; pieces the routing leaves apart are joined ideally and
  noted; a pin with no pad joins the home node and is noted. Cost on rev C: about 3.5 min of line solves on the first run (cached after), and 2.6 times the steps.
- **Why:** the engine limits its step to a `TLine`'s delay, and board sections are 1 to 100 ps,
  so `TLine` sections would force picosecond steps over millisecond UART runs. Lumped cells let
  the step follow the edges; with cells of 50 ps the model holds for edges of about 0.5 ns and
  slower (gate G5b). `TLine` sections stay possible later for long lines. Splitting the
  netlist before binding (not after) keeps every part rule unchanged and tells which pad each
  block pin sits on. Off by default so existing runs and gates do not move.
- **Gate (stated before running):** G5a: every modelled rev C net in a bench (1 V step, 0.5 ns
  rise, 50 ohm source at the home pad, 1 kohm at every other pin), Quirket vs ngspice on the
  identical netlist: tube error 1 % of p-p with a 50 ps slide, 50 % crossings within 50 ps.
  G5b: Quirket's cells vs ngspice with each section as a distributed lossless T line plus its
  DC R: 2 % of p-p, 50 ps. Report: rev C with every signal net on decodes all 8 channels with
  0 errors; the change at each receiver pin is reported.
- **Evidence:** `tests/test_layout_netlist.py`; [[Run 20261202-m5c-checks]] (G5a 0.46 %, G5b 0.59 %, worst crossing 11 ps; 33 rev C nets). G5b's reference changed before the run from ngspice T lines, which stop with "timestep too small" on 1 ps sections, to the exact frequency-domain solution. Solved cross-sections are cached per board in `runs/layout_lines.json` (keyed by stackup and a solver version).
- **Who decided:** Claude, confirmed: no (Sam asked for it to be toggleable: "do these added
  complexities integrate themselves into every sim or are these toggleable")
- **Supersedes:** none (the plan's "pi sections and `TLine`" becomes lumped cells, above)

## History
| date | decision | replaced because | who |
|---|---|---|---|
