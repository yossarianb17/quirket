# Decision log

One row per decision, appended, never rewritten. Detail lives in the milestone's `Decisions/`.
`who` is Sam only when Sam made the call; otherwise the proposer plus `confirmed: no`.

| date | milestone | subsystem | decision | evidence | who |
|---|---|---|---|---|---|
| 2026-12-01 | M0-setup | process | Code lives in a new private GitHub repo `yossarianb17/quirket`; the vault lives inside it at `vault/` | Scope doc open questions 1 and 2 | Sam ("new rep / quirket i guess. private under me") |
| 2026-12-01 | M0-setup | process | No license for now (all rights reserved while private); revisit if the code goes public | Scope doc open question 2 | Sam (deferred until going public) |
| 2026-12-01 | M0-setup | core | Solver core is option B: our own MNA solver, implicit (trapezoidal / Gear-2), Newton for nonlinear parts, variable step with breakpoints. ngspice is the test reference only | [[Core - solver]]; scope doc section "Architecture options" | Sam ("lets do it") |
| 2026-12-01 | M0-setup | process | Milestones M0-setup and M1-RS422-channel created | Scope doc roadmap | Claude, confirmed: no |
| 2026-12-01 | M0-setup | pin API | Pin API sketch v0.1 drafted for review (not adopted) | [[Pin API sketch]] | Claude, confirmed: no |
| 2026-12-01 | M0-setup | pin API | Pin API sketch v0.1 adopted as the phase 1 baseline, with the recommended defaults for the six review questions; M0 gate passed | [[Pin API]] | Sam ("Signed off") |
| 2026-12-01 | M1-RS422-channel | test cases | Gate cases: 10 m and 100 m at 115.2 kbit/s and 1 Mbit/s | [[Test cases]] | Sam ("Go") |
| 2026-12-01 | M1-RS422-channel | test cases | Eye sweep adds 300 m, 1000 m and 10 Mbit/s; data is PRBS-7 | [[Test cases]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | test cases | Cable is a generic 24 AWG 120 ohm PE pair, vf 0.66 | [[Test cases]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | parts | AM26C31 push-pull model fitted to VOL and VOD, edge calibrated to 5 ns | [[Parts - driver and receiver]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | parts | AM26C32 model: 17 k to mid bias, 5 pF assumed, +/-30 mV hysteresis, fail-safe high | [[Parts - driver and receiver]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | bridges | Lossy cable = lossless sections + skin ladders; dielectric loss off | [[Bridges - cable]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | validation | Gate measured as tube error (1 % p-p, +/-50 ps) and crossing times (50 ps); ngspice max step 1 ns | [[Validation - gate method]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | process | CI: ruff (pinned 0.16.9), pytest with ngspice, vault size check | [[Process - CI]] | Claude, confirmed: no |
| 2026-12-01 | all | numerics | Lesson: floating common mode stalls step control; give every node a DC path | [[Floating common mode stalls the step control]] | Claude, confirmed: no |
| 2026-12-01 | all | tooling | Lesson: ngspice T line needs max step <= 1 ns for 50 ps work | [[ngspice T line needs a small max step]] | Claude, confirmed: no |
| 2026-12-01 | M2-board | process | Milestone M2-board created for roadmap phase 2 | scope doc roadmap | Claude, confirmed: no |
| 2026-12-01 | M2-board | import | KiCad netlist import by rules; rev C netlist RECONSTRUCTED from design facts (real files not reachable) | [[Import - rev C netlist]] | Claude, confirmed: no |
| 2026-12-01 | M2-board | import | Channels 1-4 on USART0-3, channels 5-8 soft UART on PK0-7 (assumption) | [[Import - rev C netlist]] | Claude, confirmed: no |
| 2026-12-01 | M2-board | parts | ATmega2560 behavioral model, 14 mA ICC, U2X at 115.2k (ICC and pins unverified) | [[Parts - ATmega2560]] | Claude, confirmed: no |
| 2026-12-01 | M2-board | validation | M2 gate: far-end fixtures, traffic-window average within +/-20 % of 300 mA | [[Validation - M2 gate]] | Claude, confirmed: no |
| 2026-12-01 | all | tooling | Lesson: threaded BLAS stalls small solves; quirket defaults BLAS to one thread | [[Threaded BLAS stalls small solves]] | Claude, confirmed: no |
| 2026-12-01 | M0-setup | core | LTE tolerance scales with the largest node voltage / inductor current, not each unknown's own size | [[Core - solver]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | validation | Gate runs Quirket at reltol 1e-5 (was 1e-4) after a self-convergence check on lossy 100 m | [[Validation - gate method]] | Claude, confirmed: no |
| 2026-12-01 | M1-RS422-channel | validation | Lossy 100 m ngspice comparisons run 4 bytes instead of 16 (ngspice T-line history made 16 bytes take over 2 h) | [[Validation - gate method]] | Claude, confirmed: no |
| 2026-12-01 | all | roadmap | After M2: KiCad import (M3) first, then linked waveform + board viewer (M4), then layout-aware sim (M5), then RF bridge | [[Roadmap - priorities after M2]] | Sam (import first); order after that Claude, confirmed: no |
| 2026-12-01 | M4-viewer | board view | Board view draws from .kicad_pcb; Gerber X2 reader later | [[Board view - geometry source]] | Sam |
| 2026-12-01 | M3-kicad-import | import | Parts map through one generic rule list (Quirket field, KiCad Sim fields, part library, passives, flags); no board Python | [[Import - mapping rules]] | Claude, confirmed: no |
| 2026-12-01 | M3-kicad-import | import | Own .kicad_pcb reader, validated pad by pad against KiCad Gerber X2; schematic-to-board cross-check | [[PCB reader]] | Claude, confirmed: no |
| 2026-12-01 | M3-kicad-import | toolchain | quirket.toml beside the KiCad project; .qres result files; quirket import/check/run CLI; CI workflow template | [[Project file, results file and CLI]] | Claude, confirmed: no |
| 2026-12-01 | M3-kicad-import | rev C | Real rev C simulates as a Mega half shield: Arduino Mega fixture on A1, MCU on its own supply, TXD pull-ups as weak digital pulls, LED model; KiCad 9 netlist export used | [[Rev C setup]] | Claude, confirmed: no |
| 2026-12-01 | M4-viewer | viewer | Local browser viewer (stdlib server, canvas), .qres results, highlight both ways, voltage colouring | [[Viewer - architecture]] | Claude, confirmed: no |
| 2026-12-01 | all | tooling | Lesson: KiCad 9 files need kicad-cli 9; commit the design's netlist export | [[KiCad 9 files need kicad-cli 9]] | Claude, confirmed: no |
| 2026-12-01 | M4-viewer | viewer | `quirket view --html OUT` writes the viewer as one self-contained file (samples embedded, float64 gzip); the page answers the four API requests itself | [[Viewer - architecture]] | Claude, confirmed: no |
| 2026-12-01 | M4-viewer | viewer | Viewer controls from Sam's review: overview strip and ruler drag-to-zoom, drag pan with pointer capture, pane splitters and row heights, collapsible net groups (category, then name stem), colour picker per signal, Analysis tab with generic eye, histogram, spectrum and XY views of a signal (minus an optional second) over a chosen span | [[Viewer - architecture]] | Sam asked; design Claude, confirmed: no |
| 2026-12-01 | M4-viewer | viewer | Board colour mode (signal colours / voltage at A on all nets / voltage at A on selected nets), "Only selected nets" hides other copper, voltage scale fixed by the whole-run range of the coloured nets, colour bar and live value labels on selected nets | [[Viewer - architecture]] | Sam asked; design Claude, confirmed: no |
| 2026-12-01 | M4-viewer | viewer | Movable board labels (offset per net, remembered, double-click resets); project field in the app opens a quirket.toml folder (or its KiCad subfolder), a .toml or a .qres, runs projects on a background thread and keeps the open signals; `quirket view` takes a project or nothing; digital nets coloured by logic level (low/high/Z/X) with their own key, apart from the voltage scale | [[Viewer - architecture]] | Sam asked; design Claude, confirmed: no |
| 2026-12-01 | M0-setup | process | Repository public with the MIT license (supersedes: no license while private) | [[Process - repo and vault]] | Sam (public, "whatever the appropriate license is fine"); MIT: Claude, confirmed: no |
| 2026-12-01 | M4-viewer | viewer | Browse dialog for the project field, listing folders through the local server (projects and results marked, drives on Windows) | [[Viewer - architecture]] | Sam asked; design Claude, confirmed: no |
| 2026-12-01 | M4-viewer | security | Pre-public review fixes: escape design-file names in page HTML, serve only the three static files by name, Host check on every API request, escape < in exported data, read-only CI permissions, CI template no longer mentions a private token | [[Viewer - architecture]] | Claude, confirmed: no |
| 2026-12-01 | M6-rf | roadmap | RF bridge starts now as M6 (M5 keeps its number); stages A frequency domain, B transient, C nonlinear RF, D microstrip from PCB | [[RF - stage plan]] | Sam ("let's get a thread moving on microwave too"); numbering and stages Claude, confirmed: no |
| 2026-12-01 | M6-rf | network | Network with real per-port references (power waves); Touchstone read v1/v2, write v1 (v2 when references differ) | [[RF - network core]] | Claude, confirmed: no |
| 2026-12-01 | M6-rf | analysis | Circuit.ac / sparams: linearise at the DC bias, stamp_ac hook, ports terminated in z0 and Norton-driven; SParams and lossy-line blocks AC only until stage B | [[RF - AC and S-parameter analysis]] | Claude, confirmed: no |
| 2026-12-01 | M6-rf | lines | Lines as (Zc, gamma): RLGC with skin effect and tan d; microstrip Hammerstad-Jensen + Kirschning-Jansen (physical w/h), loss from dispersed values, complex Zc | [[RF - line models]] | Claude, confirmed: no |
| 2026-12-01 | M6-rf | validation | Stage A gate: checks A1 to A8 vs scikit-rf, ngspice .ac, closed forms and Pozar Ex. 3.7 pass | [[Run 20261201-m6a-checks]] | Claude, confirmed: no |
| 2026-12-01 | M0-setup | core | Newton converges only when no element is still limiting (diode settled at 3 V at DC before) | [[Core - solver]] | Claude, confirmed: no |
| 2026-12-01 | all | numerics | Lesson: Newton must not converge while a junction is limited | [[Newton must not converge while a junction is limited]] | Claude, confirmed: no |
| 2026-12-01 | M3-kicad-import | rev C | AM26C31 G / G# enables modelled (high-Z when G low and G# high); rev C DE = Mega D40 with R9 pull-up, left as an input so the drivers run; rails-strapped logic inputs become Tie blocks | [[Rev C setup]], [[Run 20261201-revc-gate-2]], [[Run 20261201-am26c31-enable]] | Claude, confirmed: no |
| 2026-12-01 | M3-kicad-import | parts | Rev C pins and values checked against datasheets: AM26C31 SLLS103P (all rows), ATmega2560 2549Q TQFP-100 pins, Arduino Mega pin map (ArduinoCore-avr 11b9130), LED LTST-C191KGKT DS22-2000-228 rev L; no pin mapping changed | [[AM26C31]], [[ATmega2560]], [[LTST-C191KGKT]] | Claude, confirmed: no |
| 2026-12-01 | M2-board | parts | ATmega2560 ICC 20 mA at 16 MHz (2549Q fig. 32-2) plus 0.44 mA per USART in use (table 32-1), was 14 mA from memory | [[Parts - ATmega2560]], [[Run 20261201-m2-gate-2]] | Claude, confirmed: no |
| 2026-12-01 | all | tooling | Lesson: datasheet hosts refused by the container open through the desktop browser; extract PDF text in the page | [[Datasheet PDFs open through the desktop browser]] | Claude, confirmed: no |
| 2026-12-01 | M5-layout | plan | M5 targets rev C RS422 first; four gated stages (graph, cross-sections, netlist insertion, coupling and vias); RF boards via M6 stage D | [[Layout - plan and first target]] | Sam (chose "Rev C RS422 first"); stages, gates and M6-D split: Claude, confirmed: no |
| 2026-12-01 | all | process | No board design files (KiCad, Gerbers, layouts) in the repo; rev C RS422 stays as the one example board; other boards' results stay out | [[Engineering rules]], [[Rules card]] | Sam ("don't publish design files. it can live as an example board") |
| 2026-12-01 | M5-layout | layout | Per-net copper graph: pads, vias, zone islands, junctions; segments plus zero-length overlap links (thermal spokes by fill vertices on pad copper); routed totals and pad-to-pad paths kept apart | [[Layout - net graph]], [[Run 20261201-m5a-checks]] | Claude, confirmed: no |
| 2026-12-01 | M5-layout | validation | Stage A gate: rev C connectivity vs DRC (0 unconnected), copper kept, pair skews vs the board's pair_skew.txt within 0.01 mm | [[Run 20261201-m5a-checks]] | Claude, confirmed: no |
