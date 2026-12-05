# Decisions: RF / bias feeds (DC on RF nets)

## 2026-12-05: a held net is an AC ground; biased RF nets run on both sides by superposition

- **What:** in `Circuit._partition` (transient run with an RF side):
  - *Held nets.* A net a supply holds against ground (an ideal voltage source to ground or
    to a held net, a regulator's output: `held_nets`) is an AC ground at the carrier. The RF
    domain grows through passives as before but not past a held net.
  - *Both sides.* Elements whose nets are all in the RF domain go to the RF side; when their
    part of the domain is DC-fed (it holds a held net or a non-passive, non-RF element), they
    go to the transient side as well, so the run solves the bias on RF nets (`res.v("RF_OUT")`
    is the DC there, `res.rf` the carrier). Exact for linear passives (superposition).
  - *Nonlinear parts on biased RF nets* (a diode, a varactor, an ESD clamp) are linearised on
    the RF side at the transient's operating point at each sample (junction limiting settled
    first); the operating point joins the envelope's state key at 1 mV. Their nodes are
    recorded in the run.
  - *Behind the AC ground.* An element that touches the RF domain only at held nets (a logic
    part's supply pin, the regulator itself) stays on the transient side; a held net whose
    holder is not on the RF side gets a 0 V source to ground there (`ACGND:<net>`).
  - *An RF block's own supply draw* is marked `dc_only` (element attribute): transient side
    only, left out of every small-signal solve (envelope, `Circuit.sparams`, `Circuit.ac`).
    `RFAmp`'s supply resistor is one, so `vdd` may be its RF output (bias through the output
    choke).
  - *Projects:* `[blocks] U2 = { touchstone = "...", bias = { pin = "8", idd, v_on, v_off } }`
    makes a two-port an `RFAmp` whose gain follows the DC on that pin; `net = "+5V"` instead
    of `pin` when the file already holds the bias network (an eval board's choke, the part
    `covered_by`).
  - Still refused: a non-passive element between an RF net and a net no supply holds.
- **Why:** PCB team trial (2026-12-05): "It can't feed DC bias onto an RF net, so the LNA board
  has to run without its +5V supply" (a private trial board). Alternatives: (a) a dedicated bias-tee block: rejected,
  it covers one topology, while chokes, resistive feeds, clamps and varactors on RF nets are
  all the same split; (b) solving everything at device level (harmonic balance): exists for
  nonlinear RF work, too costly as the default for a quasi-static envelope.
- **Evidence:** `tests/test_bias_feed.py`: choke feed (DC exact, carrier vs nodal closed form
  1e-6, vs `Circuit.sparams` 1e-6); bias following a supply ramp; amplifier biased through its
  output (DC, idd, envelope gain = `Circuit.sparams` within 1e-6 dB); gain following its supply
  ramp (1 %); TVS on the held rail leaves the carrier unchanged (1e-9); reverse-biased junction
  on a biased RF net at CJO / (1 + V / VJ)^M (1e-4); unheld feed refused; a KiCad board with a
  `[[supply]]`, a TVS and `bias = { pin }` or `{ net }`. A local re-run of the private trial
  board that hit the gap now runs with its supply; its results stay in the project files.
- **Who decided:** Sam asked for the gap closed (quoted above); the design, Claude,
  confirmed: no.
- **Supersedes:** in [[RF - envelope]] (2026-12-01), "an element across both, or a source,
  driver or junction on an RF net, is an error (bias tees later)".

## History
| date | decision | replaced because | who |
|---|---|---|---|
| 2026-12-01 | an element across RF and non-RF nets, or a source or junction on an RF net, is an error | DC feeds onto RF nets are needed (trial, 2026-12-05) | Claude |
