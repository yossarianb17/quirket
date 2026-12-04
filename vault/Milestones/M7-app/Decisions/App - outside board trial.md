---
milestone: M7-app
topic: gaps found importing and testing an outside KiCad 5 board
confirmed: no
---
# App - outside board trial

Sam asked (2026-12-03): "find an interesting board which is modeled in kicad. find a
description of what the board does. import the board to quirket, model the components, and
perform a test to verify claims about the boards functionality." The board was a published
MIT-licensed KiCad 5 RF filter; its files and results stay in the project files, not here.
Each gap below was fixed in Quirket, with a test, rather than worked around.

## 2026-12-03: KiCad 4 and 5 PCB files read like current ones

- **What:** `read_pcb` takes `module` as well as `footprint`, and legacy arcs (`start` = centre,
  `end` = first point, `angle` = sweep) as start, mid and end. A footprint whose reference is
  still pcbnew's `REF**` is board-only, like KiCad 6's `board_only` attribute.
- **Why:** the board's PCB read as zero footprints, so `quirket check` listed every part as
  missing; its GND mounting holes showed up as schematic mismatches.
- **Limits:** the sweep direction of legacy arcs (clockwise on the page) is from KiCad's file
  format notes, not checked against a KiCad 5 install. It changes the drawn side of an arc, not
  its length.
- **Evidence:** `tests/test_open_board_gaps.py::test_a_kicad5_pcb_reads_its_modules_and_legacy_arcs`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: a part's pin names a net (`J1.1`) wherever a net is asked for

- **What:** `Project.port_node`, test-bench drives (board and system benches) and a user test's
  `board.v`, `board.sparams`, `board.gain_db` and `board.rf` take `REF.PIN` for the net on that
  pin, at the pin's own node where copper is modelled. A real net of that name wins.
- **Why:** an unlabelled board's nets are `Net-(C1-Pad2)`; a test had to know KiCad's
  auto-names to reach its own connectors.
- **Evidence:** `tests/test_open_board_gaps.py::test_a_part_pin_names_an_unnamed_net`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: `quirket test` runs a project's own test from the command line

- **What:** `quirket test PROJECT [TEST] [--set NAME=VALUE] [--bench B] [-o OUT]`: the app's
  run of a `tests/` function, printed; exit 1 when a check fails. No TEST lists them. Without
  `-o` the run is saved in the project's `runs/` like an app run, so the app lists and shows it.
  `quirket import PROJECT` now reports the project's own mapping (its `[blocks]`, `[params]`).
- **Why:** user tests ran only inside the app; CI and scripts had no way in. Sam, on a run made
  from the command line: "we have to run the test again to see it in the app?" The import report
  showed default rules while runs used the project's `[blocks]`, so the two disagreed.
- **Evidence:** `tests/test_open_board_gaps.py::test_the_command_line_runs_a_projects_test`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: ngspice is an S-parameter reference for Verify S-parameters

- **What:** `verify_sparams` takes `reference = ngspice` with `f_start`, `f_stop`, `points`,
  `sweep` (lin, dec): `quirket.io.ngspice.sparams` runs `.ac` on the circuit's SPICE netlist,
  each port driven in turn behind z0 (`rshunt = 1e12` gives series-capacitor nodes a DC path).
- **Why:** a frequency-domain board could be checked against a Touchstone file only; the
  engineering rule asks for ngspice where it applies.
- **Evidence:** `test_verify_sparams_against_ngspice` (1e-3 dB).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: parts' own parasitics, and coils described by their winding

- **What:** `Capacitor(esl, esr)`, `Inductor(rs, cp, rp)` (0 leaves each out); library parts
  `AirCoil` and `ToroidCoil` (`quirket.parts.coils`). Model note: [[Wound coils]].
- **Why:** the board's coils are given as winding notes (turns, core, wire), not values to
  trust; real coils have loss and self-resonance.
- **Evidence:** `test_lossy_parts_and_coils_match_ngspice` (1e-6 relative), skin-effect limits,
  Wheeler's formula (1 %).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: second trial, a mixed-signal board: I2C, clock synthesiser, MCU, regulator

Sam (2026-12-03): "we need something that contains digital, analog, and rf mixed behavior."
The board was a published GPL-3 KiCad 5 design (MCU programs a clock synthesiser over I2C,
whose outputs go through LC low-pass filters to SMA jacks, powered by an LDO). Its files, the
port of its firmware and its results stay in the project files.

- **What:** new general parts and modules, each with a model note and tests:
  `quirket.digital.i2c` (controller and target on open-drain pins, clock stretching, repeated
  START, transfer logs; UM10204 timing), `Si5351A` ([[Si5351A]]: AN619 register decode, outputs
  as square-wave harmonics on listed RF tones), `ATmega328P` ([[ATmega328P]]: TQFP-32 pins,
  Python firmware, TWI with the TWBR rounding), `AP1117-xx` ([[AP1117]]) on a new core
  `Regulator` element (min(Vnom, Vin - Vdrop), output current drawn from the input).
- **Why:** none of these existed; a board that is digital, analog and RF at once needs a bus
  between blocks, a part whose RF output follows digital state, and a supply that is not a bench
  source.
- **Evidence:** `tests/test_mixed_signal_parts.py`: regulator vs ngspice (1e-4 V); I2C write,
  read back, NACK, missing pull-up, SCL rate; Si5351 P1/P2/P3 round trip, a 7.04015 MHz plan
  within 0.03 Hz, fundamental power into 50 ohm against 2 VDDO / pi (1e-6 dB), 3rd harmonic
  ratio; MCU firmware programs the Si5351 and reads it back.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: an RF source may give each tone its own level

- **What:** an `RFPort` amplitude callable with `per_tone = True` takes `(t, f)`; the envelope
  (quasi-static and dynamic) keeps source phasors per carrier (`Envelope.amps_c`;
  `available_dbm(source, f)`).
- **Why:** a clock's harmonics are one source with a different level at each carrier. One port
  per harmonic would have put the source impedance in parallel several times.
- **Evidence:** RF and envelope tests unchanged; the Si5351 tests above.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: S-parameter ports replace RF terminations on their own net

- **What:** in `Circuit.sparams` and `ngspice.sparams`, an RF source or load (`RFPort`) on the
  same net as a measurement port is left out for that sweep, as a VNA cable replaces the
  generator at that connector; terminations elsewhere stay. An `RFPort` exports to SPICE as
  its z0 resistor.
- **Why:** closes the open item from the first trial: a bench's `load` drives (and now a part's
  own RF output) loaded the ports, so a filter read 6 dB of loss.
- **Evidence:** `test_sparams_port_replaces_rf_termination_on_its_net` (Quirket and ngspice).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** the open item "S-parameters taken under a bench ... include those terminations"

## 2026-12-03: a net with no DC path is tied to ground; a regulator's output is a rail

- **What:** `Circuit._setup` finds nets reached only through capacitors, current sources or RF
  ports (`floating_nets`) and ties each to ground through `RSHUNT` = 1 Gohm, listing them in
  `circuit.floating` (as ngspice's `rshunt`). Blocks name output pins that make a supply rail
  (`RAIL_PINS`, the AP1117's VOUT); the project treats those nets as rails, so pull-ups on
  them become digital pulls.
- **Why:** leaving out a part (an oscillator's divider) left a coupling capacitor floating and
  the transient failed at t = 0 on a singular matrix; I2C pull-ups to an LDO's output were an
  analog-digital clash.
- **Evidence:** `test_floating_net_is_tied_and_runs`, `test_regulator_output_is_a_rail_for_pull_ups`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: oscillators and value-less passives at import

- **What:** an oscillator module (`X` prefix with a MHz value, or "oscillator" in its symbol or
  footprint) is classed with crystals, before connectors. A resistor, capacitor or inductor
  whose value is only "R", "C" or "L" is flagged "no value" unless `[params]` gives it one.
- **Why:** the board's 25 MHz and 16 MHz oscillators were reported as connectors, and LED
  resistors drawn as "R" failed to parse.
- **Evidence:** `test_library_maps_the_new_parts`.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## 2026-12-03: third trial, a sampling mixer: switches, flip-flops, in-amps, a sine in time

Sam (2026-12-03): "merge. let's find another board and keep learning lessons". The board was a
published GPL-3 KiCad 7 receiver module (divide-by-4 flip-flop quadrature generator, FET
multiplexer as a double-balanced sampling detector, MMIC gain block, transformer, in-amps,
LDO references; assembly options by 0 ohm jumpers). Its files and results stay in the
project files.

- **What:** core `Switch` (a conductance a digital input ramps between r_off and r_on) and
  `Amplifier` (VCVS with pole, output resistance and rail limits; its region moves one step at
  a time so a clamp inside a feedback loop converges) elements; `Tones` source values and a
  `SineSource` block; bench drives `sine = Hz` (a generator as a waveform behind z0, where
  `rf` stays the envelope) and `r = ohms` (a resistor to ground); `Block.voltage(pin)` reads an analog voltage from the digital side
  (the engine's supply probe), so a part's timing follows its supply; `[bench.NAME.blocks]`
  replaces `[blocks]` entries per bench (`"default"` drops one): assembly options; a
  `[blocks]` block entry takes `pins = { NAME = "number" }` for generic blocks; logic inputs on
  an analog net with no logic driver read it through a `LogicInput` (2.0 / 0.8 V). Parts:
  [[SN74AC74]], [[SN74CBT3253]], [[AD8226]], [[AP2120]], [[GALI-39]], a generic `Transformer`.
- **Fixed on the way:** SPICE export gave two nets one name when they differed only in
  characters SPICE rejects or in case (`IN-` / `IN+`), and split element names holding spaces
  (a supply named "5 V"); run folders started in the same second collided.
- **Why:** none of this existed; a sampling mixer is RF, digital timing and analog at once,
  and only a transient with real waveforms through switches shows it.
- **Evidence:** `tests/test_qsd_parts.py` (20 tests): switch and sine vs ngspice (0.1 % of the
  held swing), amplifier and AD8226 vs ngspice (2 and 5 mV), in-amp gain within 0.1 % and
  bandwidth within 15 % of Rev. D Table 2, GALI-39 S21 within 0.1 dB, flip-flop divide-by-4
  in quadrature with its datasheet delay. The whole board (40 m bench, 60 us) against ngspice:
  in-amp outputs within 1.3 mV of a 0.43 V swing.
- **Who decided:** Claude, confirmed: no
- **Supersedes:** the open item "a bench sets parameters but not a part's block".

## A late flip-flop input is unknown unless the user picks otherwise (2026-12-03)
- **What:** the SN74AC74 takes `late` = "unknown" (default), "old" or "new" for a D that changes
  inside the setup time. It kept the old D before.
- **Why:** the datasheet does not say what Q does. Keeping the old D turned a 0.3 ns miss into a
  clean divide-by-8, which read as a result. Unknown cannot be mistaken for one.
- **Evidence:** a divide-by-4 fed back on itself at 114 MHz, 5 V: "old" divides by 8, "new" by 4,
  "unknown" stays X; a lone flip-flop recovers at the next good edge (`tests/test_qsd_parts.py`).
- **Not changed:** typical or worst-case numbers are test design; a bench sets them with
  `[bench.NAME.params.REF]`.
- **Who decided:** Sam approved the setting; the default is Claude's, confirmed: no

## 2026-12-04: fourth trial, a transceiver motherboard: transistors, I2C behind a level shifter, switched rails

Sam (2026-12-03, through the coordinator): "lets do another board". The board was a published
CC0 KiCad 6 HF transceiver motherboard (2SC3357 and MMBT3904 amplifier stages with ferrite
transformers, AS169-73 RF switches, PCA9554A / MCP4725 / 24CW640 on I2C through a BSS138 level
shifter, PTT switching 13.8 V and 8 V TX / RX rails with Si2369 P-MOSFETs). Files and results
stay in the project files.

- **What:** SPICE-level transistors: core `BJT` (Gummel-Poon) and `MOSFET` (level 1) elements
  with nonlinear junction and transit-time charge (`Element.stamp_q`; the engine integrates
  q(x) with its own history), pnjlim and SPICE's fetlim / limvds; unmodelled card parameters
  refused by name. Logic outputs into analog loads (`LogicOutput`, inserted by
  `bridge_analog_outputs`; open-drain pins switch to ground and read the bus back), so an I2C
  bus runs through a MOSFET level shifter. A bench `i2c` drive (`I2CScript`), targets that NACK
  their address while busy (`on_address`), DAC outputs (`DriverHandle.to`). Logic inputs on a
  net take the strictest thresholds of the parts on it. Parts not fitted by value ("DNI",
  "100n DNP") or KiCad's DNP flag; upper-case P / N / U value suffixes. `Transformer` takes a
  ferrite core (turns, AL, mu_i, complex mu at f_core) for magnetising L and core loss.
  `Board.sparams` / `gain_db` / new `Board.dc` linearise the run itself at a time (switches,
  drivers and sources in their state then: `Engine.linearise_at`) for boards with no RF side.
  The first step after a breakpoint is checked by step doubling. Parts:
  [[Discrete transistors]], [[I2C peripherals]], [[AS169-73]], [[Logic and regulators]].
- **Why:** the board needed every one: bias and gain claims are transistor claims, the I2C bus
  crosses analog parts, and the PTT sequence is logic driving power MOSFETs. Linearising at
  t = 0 read the board before its logic had settled (both RX and TX rails half on).
- **Evidence:** `tests/test_devices.py` (9) against ngspice: bias 1 mV, AC gain 0.03 %,
  switching and PNP transients within 1 % / 2 mV; `tests/test_io_parts.py` (9),
  `tests/test_logic_bridge.py` (2), import tests. On the board: 343 of 422 parts map; I2C
  answers at 0x38, 0x50, 0x62 through the shifter, DAC within 1 mV; 2SC3357 stages 1.895 V
  base, 1.08 V emitter, 36 mA (schematic 1.9 V / 1.2 V / 40 mA); left-to-right gain 13.8 dB at
  45.1 MHz (schematic 14 dB with the pad); the AS169 switches select the powered stage in both
  modes; the 13.8 V rails overlap 0.23 ms at a mode change, the TX 8 V rail stays above half
  1.5 ms after unkey (22 uF behind R911 feeds it back).
- **Who decided:** Claude, confirmed: no
- **Supersedes:** none

## Open (found, not fixed)
- A trace on a layer whose ground is a same-layer pour (no plane below) is modelled as R only,
  no inductance; at 50 MHz and up a few cm of trace matters. Needs a model choice.
- Si5351 drive strengths below 8 mA: the datasheet gives the output impedance at 8 mA only, so
  2, 4 and 6 mA are modelled as 8 mA and flagged by `Si5351A.problems()`.
- USB (V-USB on two GPIO pins) is not modelled; host requests reach firmware as timed commands.
- No generic LED: an LED with no part number has no model (no VF to cite).
- No native KiCad 6+ schematic (`.kicad_sch`) reader: a KiCad 7 board came in through
  `netlist_from_pcb` (kicad-cli is not installed here).
- No part tolerances or Monte Carlo: a claim about balance (I/Q, image rejection) from 1 %
  parts cannot be tested; the model is exactly symmetric.
- The t = 0 operating point is solved before the logic settles (a gate's output is still at
  its initial level), so a run starts with rails a settled board would not have; long
  discharges then show up early in the run. `Board.dc` reads the settled state instead.
- AS169-73 pin numbers come from a third-party table; the Skyworks drawing could not be read.
- Ferrite cores are fitted at one frequency (complex mu at f_core); the 10T BD_RF_AMP
  transformer at HF has no mu figures yet. J310 JFETs, ADE-1 mixers, LM380, LMC6482, DG449,
  BAT54, crystals and the 45 MHz crystal filter have no models on this board.
- Mini-Circuits pages refuse automated fetches; GALI-39 uses the die sheet, the ADT4-6T has no
  library part (a generic `Transformer` with guessed inductance in the project).

## History
| date | decision | replaced because | who |
|---|---|---|---|
