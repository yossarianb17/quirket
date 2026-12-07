# Decision log: summary

> Summary layer, 3.5 KB max. The full log ([[Decision log]]) is over 15 KB: read it by
> section or grep it (`grep "M5-layout" "vault/Decision log.md"`), never whole.

## How to use the log
- One row per decision, appended, never rewritten; detail lives in each milestone's
  `Decisions/`, and each milestone note's "Design today" names the current choices.
- `who` is Sam only when Sam made the call; otherwise the proposer plus `confirmed: no`.
- To find current decisions for an area, read the milestone note first, then grep the log for
  its milestone name or subsystem.

## Where the decisions are (rows per milestone, 2026-12-02)
| Milestone | Rows | Start from |
|---|---|---|
| M0-setup | 9 | [[M0-setup]]: own MNA solver (Sam), pin API |
| M1-RS422-channel | 10 | [[M1-RS422-channel]]: parts, cable bridge, gate method |
| M2-board | 6 | [[M2-board]] |
| M3-kicad-import | 6 | [[M3-kicad-import]]: PCB reader, roadmap after M2 |
| M4-viewer | 8 | [[M4-viewer]]: board view from the PCB file (Sam) |
| M5-layout | 21 | [[M5-layout]]: rev C first (Sam), net graph, openEMS reference (Sam), traces as lumped cells and planes as reduced resistance, off by default; stage D coupling and vias with field-solved via capacitance; vias in pads join their pads, tracks join pads and vias they cross (crossed pads add excess C), connectivity checked against the netlist; crossed-pad reflection above 6 GHz a known gap (Sam); stackup source, conformal mask and etch |
| M6-rf | 24 | [[M6-rf]]: stage plan, network core, envelope (B1, B3 dynamics), comms (E1), data ranges, nonlinear blocks (C1), phase noise and loops (E2), board lines (D1) |
| M7-app | 63 | [[M7-app]]: general app (Sam), systems of boards, stage A gate (A2b, Sam), shell, tests, verification, editing and UX, parts and results, layout views, components, RF board import, test benches, copper warnings, multi-board transient view, Test benches page, viewer browser test, runs over a pipe, MCP server for agents |
| M8-mixed-signal | 19 | [[M8-mixed-signal]]: engine gaps for mixed-signal boards; digital lookahead, transaction buses, ADC/DAC types, protocol registry, noise analysis, timing checks, lossy lines in transient, HDL co-simulation, PDN impedance, IBIS buffers, phase noise and jitter, ACLR and masks, coupled lines, plane cavities and mounting L, supply behaviour (parts powered, bench supplies, RFAmp draw) |
| all | 10 | [[Engineering rules]], [[Rules card]], [[Lessons learned]] |

## Standing rules from Sam recorded in the log
- Code in `yossarianb17/quirket`, vault inside it.
- No board design files in the repo; rev C RS422 is the one example board (2026-12-01).
- The app is the goal; boards are examples for building general tools (2026-12-02).
- Generic app: tests and boards are user-defined in the project, nothing in `src/` is shaped to
  one board (2026-12-02).
- Speed-ups are general: any computer uses its own cores and GPU, detected at run time,
  nothing tuned to one machine; the core count is a user argument, not all cores (2026-12-04).
