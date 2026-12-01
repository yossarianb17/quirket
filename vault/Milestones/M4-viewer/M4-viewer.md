---
milestone: M4-viewer
phase: 4
status: gate passed
release_of_record: none yet
---
# M4-viewer

> Summary layer, 3.5 KB max.

## Goal
A waveform viewer linked to a board view: nets added to the waveform view light up on the
copper, clicking copper adds its net, and the board can be coloured by voltage or current at the
cursor time. The aim is to scrutinize a real PCB, not just the circuit.

## Requirements (Sam's words, dated)
- 2026-12-01: "I'm also interested in developing visualization tools. a way to inspect the
  particular behaviors of individual nets and view the actual nets in some sort of waveform
  viewer+ gerber visualizer. it could work like a typical waveform viewer where we select
  signals or nets to view and as they are added to the visualizer their respective nets on the
  gerber are highligted. the goal is to allow someone to really scrutinize the design and
  behavior of a pcb, not just the concept of the circuit"

## Targets and gate (proposed, confirmed: no)
| Target | Reference | Tolerance | Status |
|---|---|---|---|
| Net highlight is exact | `.kicad_pcb` pads/tracks/vias/zones per net | identical sets on rev C | pass ([[Run 20261201-m4-checks]]) |
| Viewer values match results | stored results file | exact | pass |
| Interactive on the rev C run | timing (headless Chromium here) | redraw under 50 ms | pass |

Plan: [[Roadmap - priorities after M2]].

## Design today
`quirket view` ([[Viewer - architecture]]); board drawn from `.kicad_pcb`, Gerber X2 reader
later ([[Board view - geometry source]], Sam).

## Open items
- [x] Sam: board view source: PCB file, Gerber X2 later
- [ ] Gerber X2 reader for boards from other CAD tools
- [ ] Sam: try it on rev C and say what to add
