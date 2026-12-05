# Quirket

A Python-native, pin-level circuit simulator. Every IC is a Python class defined at its pins,
a board is a netlist of those blocks, and one time-stepped engine runs digital, analog and
(later) RF parts on the same timeline.

**Status:** simulates a real board. A KiCad project plus a short `quirket.toml` (supplies,
what plugs into each connector, the stimulus) runs end to end; the RS-422 rev C board in
`boards/rs422_uart_revC/` is the worked example. A browser viewer shows any net's waveform and
lights up its copper on the PCB.

## Install and use

```
git clone https://github.com/yossarianb17/quirket.git
cd quirket
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -e .

quirket run boards/rs422_uart_revC          # simulate, save runs/rs422_uart_revC.qres
quirket run boards/rs422_uart_revC --layout  # same, with the routed traces from the .kicad_pcb
                                              # ([layout] coupling = true, vias = true add crosstalk and vias)
quirket view                                 # open the viewer; type a project or .qres
quirket view boards/rs422_uart_revC          # or run a project and open it directly
quirket view run.qres --html run.html        # one self-contained page to share
quirket import my_board.kicad_pro            # how each part maps to a model
quirket check my_board                       # schematic against .kicad_pcb
quirket test my_board                        # list the project's own tests (tests/*.py)
quirket test my_board claims --set limit=3   # run one, print its numbers and checks
```

### Agents (MCP)

`quirket mcp` serves Quirket to any agent over the Model Context Protocol (standard input and
output): import boards, describe a project's parts and models, list and run its tests, read
runs and `.qres` results. Add it to the agent's MCP settings as the command `quirket` with the
argument `mcp`, for example:

```json
{"mcpServers": {"quirket": {"command": "quirket", "args": ["mcp"]}}}
```

The server's `guide` tool explains projects, tests and result files
(`src/quirket/agent_guide.md`, plus reference topics made from the code's docstrings). A
project's own Python runs only in folders the user has trusted: `quirket trust FOLDER`.

### RF and microwave (M6 stage A: frequency domain)

```python
import numpy as np
from quirket import Circuit
from quirket.blocks import Resistor
from quirket.rf import MicrostripLine, SParams, touchstone

c = Circuit("rf")
c.add(SParams("LNA1", "amp.s2p", port1="RF_IN", port2="M"))
c.add(MicrostripLine("TL1", p1="M", n1="GND", p2="RF_OUT", n2="GND", length=0.02,
                     w=1.1e-3, h=0.5e-3, er=4.3, tan_d=0.02))
net = c.sparams(np.linspace(0.1e9, 6e9, 301), ["RF_IN", "RF_OUT"])   # S at the DC bias
touchstone.write(net, "chain.s2p")
```

`Circuit.ac` gives small-signal node voltages; `quirket.rf.Network` does S/Z/Y/ABCD, cascade
and renormalisation; `quirket.rf.lines` has ideal, RLGC and microstrip lines. S-parameter and
lossy-line blocks are frequency-domain only (no time-domain S-parameters yet). Checks against
scikit-rf, ngspice `.ac` and textbook results: `python validation/m6_checks.py`
(`pip install -e ".[rf]"`).

### RF on the shared timeline (M6 stage B1: circuit envelope)

Nets with an `RF` pin (and the passives hanging off them) carry a complex envelope at the
carrier. `Circuit.run` runs the transient without them, then re-solves the RF network at the
carrier as switches and amplifiers follow their logic and supply pins:

```python
res = c.run(6e-6)                       # c holds RFSource, SPnT, filters, RFAmp, RFLoad
res.rf.gain_db("RX", "ANT")             # transducer gain over time (Waveform)
res.rf.dbm("RX")                        # power into 50 ohm at a net, dBm
res.rf.snapshot(5e-6, freqs)            # S-parameters with the block states at t = 5 us
```

Saved runs keep the envelope: `quirket view run.qres` lists RF nets as `rf:NET` power rows
(dBm) beside the logic and supply rows, and an RF snapshot pane shows the S-parameters of the
state at cursor A. An `RFSource` can carry several tones (`f=[1.485e9, 2.297e9]`, e.g. one per
band of a band-select board); each carrier is solved on its own, the rows become
`rf:NET@1.485GHz`, and `res.rf.dbm("RX", f=1.485e9)` picks one. The board mode "RF power at
cursor A" colours the layout's RF tracks by power, so the active path lights up as the switches
change. This envelope is quasi-static: the RF network settles instantly. Example:
`python examples/rf_front_end_envelope.py plot.png run.qres`; checks against demodulated ngspice
transients: `python validation/m6b_checks.py`.

`res.rf.dynamic(dt)` (stage B3) integrates the envelope equations instead, so filters ring,
lines delay and paths settle after a switch change. Lumped parts are exact; S-parameter blocks,
switches and lines get rational models fitted over the band (`fit_report()` lists poles and
fit errors). It has the same methods (`dbm`, `phasor`, `demodulate`...) at steps of `dt`.
Checks against ngspice transients: `python validation/m6b3_checks.py`.

### Bit error rate through a board (M6 stage E1)

`quirket.comms` sends BPSK or QPSK (RRC shaped, PRBS or random bits) through a channel taken
from S21 of an RF path, with noise from the chain's noise figure, and gives BER against Eb/N0
at the antenna (N0 = k 290 K) by Monte Carlo or a semi-analytic method that reaches 1e-9:

```python
from quirket.comms import Link, Modem, network_channel
ch = network_channel(net, fc=1.8e9)                 # S21 of a Network or a res.rf.snapshot
link = Link(Modem("qpsk"), rs=5e6, channel=ch, nf_db=2.5)
r = link.semi_analytic(np.arange(0, 16, 0.25))      # r.ber, r.ideal, r.at_ber(1e-6), r.evm_db
```

The reference receiver (matched filter, timing and carrier from known symbols, no equaliser)
leaves the board's own penalty: noise figure plus intersymbol interference from ripple and
group delay. Signals computed after a run can be saved with `save(..., series=...)` and appear
in the viewer as `bb:` rows. Example: `python examples/comms_ber.py plot.png`; checks against
the theory curves: `python validation/m6e_checks.py`.

`ber_table(bands, rates)` runs that per band, symbol rate and carrier position (centre and both
edges) and splits the penalty into filtering and noise figure; `res.rf.leakage(states, tones)`
gives |S21| of a switched path per state and test tone. A Touchstone file that stops short of
the sweep can be stretched with `Network.extended`, and `unknown_tol_db=` then reports any
result that depends on the stretched part as unknown instead of a number
(`python examples/band_select_ber.py`).

### Compression, limiters and blocking (M6 stage C1)

`quirket.rf` has memoryless envelope blocks built from datasheet numbers: `Compression(gain_db,
oip3_dbm, p1db_dbm)` (AM/AM, optional AM/PM), `Limiter(il_db, p_limit_dbm)` and the exact
envelope of a passband `Polynomial`, each with `p1db()`, `two_tone()` and `oip3()`.
`quirket.comms.ChainLink` sends a modem at an absolute level through linear channels, those
blocks and `NoiseSource(nf)` stages, with `Interferer`s (tones or modulated carriers) at
offsets in the same envelope, so desensitisation, cross-modulation and intermodulation reach
the BER:

```python
from quirket.comms import ChainLink, Interferer, Modem, NoiseSource
from quirket.rf import Compression, Limiter
stages = [Limiter(0.3, 11.5), NoiseSource(1.5), Compression(20, 30, 18), NoiseSource(8)]
cl = ChainLink(Modem("qpsk", span=48), 5e6, stages, [Interferer(300e6, 0.0)])
r = cl.semi_analytic(np.arange(-100, -80, 0.5))     # per wanted input dBm; cl.monte_carlo(...)
```

Example: `python examples/blocking_ber.py plot.png` (sensitivity against blocker level for
two orders of the same parts); checks against ngspice and datasheets:
`python validation/m6c_checks.py`.

`quirket.comms.PhaseNoise` turns an oscillator's L(f) mask (dBc/Hz at offsets) into a sampled
phase, and `LoopReceiver` replaces a `Link`'s reference receiver with the loops of a real
demodulator (Gardner timing, decision-directed carrier, each set by its noise bandwidth), with
a carrier offset and a sample clock offset if wanted:

```python
from quirket.comms import Link, Loop, LoopReceiver, Modem, PhaseNoise
lo = PhaseNoise([(1e3, -70), (1e4, -80), (1e5, -95), (1e6, -115)])
rx = LoopReceiver(Link(Modem("qpsk", sps=8), 1e6), carrier=Loop(10e3), timing=Loop(5e3),
                  phase_noise=lo, cfo_hz=2e3, sco_ppm=50, settle=500)
r = rx.monte_carlo([5, 6, 7])   # r.extra["slips"]: blocks where the carrier loop slipped
rx.residual_phase_var()         # linear prediction of the phase error the loop leaves
```

Checks against closed forms (mask integral, the loop's linear error transfer, QPSK with a
Gaussian phase error): `python validation/m6e2_sync_checks.py`.

With `[layout]` modelling a board's RF nets, `[rf] board_lines = true` turns each RF-only net's
routed segments into distributed lines (`quirket.rf.board`): the field-solved cross-section's
Z0 and eps_eff, microstrip dispersion, conductor and dielectric loss, instead of lumped cells.
Checks against openEMS over 3 to 10 GHz: `python validation/m6d_checks.py` (bench:
`validation/benches/openems_rf_lines.py`).

### FPGA and CPLD parts from their HDL (M8)

A part can run its own Verilog/SystemVerilog through [Verilator](https://verilator.org)
(install it; it is not shipped). Ports become pins, matched to KiCad pin names:

```toml
[blocks.U3]
hdl = { top = "rx_top", sources = ["rtl/*.sv"], probes = ["core.state"] }
io = { standard = "LVCMOS33", drive = 8 }
```

or in Python `quirket.hdl.hdl(top=..., sources=[...]).block("U3", clk="CLK", ...)`. Quirket
owns time: the design settles when an input changes, builds are cached by source hash,
`streams` put valid/ready handshakes on `Bus` pins, and a `fallback` Python block runs when
Verilator is missing. See `quirket.hdl`.

## Direction

- Our own modified-nodal-analysis (MNA) core with implicit, variable-step integration and
  breakpoints at signal edges. Decision: `vault/Milestones/M0-setup/Decisions/Core - solver.md`.
- Digital blocks are event-driven on the same clock; RF nets carry a complex envelope at a
  carrier on that same timeline (M6 stage B).
- ngspice is the reference we check analog results against, in the test suite only.

## Layout

```
src/quirket/     core/ (netlist, mna, scheduler), blocks/ (parts), bridges/, rf/, io/
tests/           unit tests; tests/reference/ holds the ngspice comparison benches
validation/      runs/<milestone>/<run id>/ generated by the test harness
examples/        example boards and scripts
tools/           repo tools (vault_sizes.py)
vault/           knowledge vault (Obsidian): decisions, milestones, lessons, rules
```

Start with `vault/README - start here.md`.

## Development

```
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest
python tools/vault_sizes.py
```

## License

MIT, see `LICENSE`.
