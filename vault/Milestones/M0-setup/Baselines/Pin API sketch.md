---
milestone: M0-setup
status: adopted v0.1 (Sam signed off 2026-12-01)
date: 2026-12-01
---
# Pin API sketch (v0.1)

> **Adopted 2026-12-01.** Sam: "Signed off". He gave no answers to the questions below, so the
> recommended defaults stand (see Resolution at the end). Changes now go through a decision
> in [[Pin API]].

How a part, a board and a simulation look in Quirket. Nothing here runs yet: this is the
interface phase 1 will build, so it's cheap to change now and expensive later. Questions for
you are at the end.

## The idea in one paragraph

A **block** is a Python class for one part. It declares its **pins** (analog, digital or RF)
and its **parameters** (numbers from the datasheet). A **circuit** is a set of blocks whose pins
are tied together into **nets**. `circuit.run()` simulates it and hands back waveforms you can
plot, measure and assert on in tests. Analog nets obey Kirchhoff's laws, so a driver pin is
loaded by the cable it drives; digital pins pass timed events; both share one timeline.

## 1. A simple part: the AM26C32 receiver (one channel)

```python
from quirket import Block, Analog, Digital, Param


class AM26C32(Block):
    """One channel of the AM26C32 quad differential line receiver.

    Datasheet: TI AM26C32 (revision cited in phase 1). Values below are placeholders.
    """

    # Pins
    A   = Analog()              # non-inverting input
    B   = Analog()              # inverting input
    Y   = Digital(out=True)     # logic output
    VCC = Analog()
    GND = Analog()

    # Parameters: value, unit, description. Override per instance: AM26C32("U2", t_pd=20e-9)
    r_in = Param(17e3,    "ohm", "input resistance to the internal bias point")
    c_in = Param(5e-12,   "F",   "input capacitance")
    hyst = Param(35e-3,   "V",   "input hysteresis")
    t_pd = Param(17e-9,   "s",   "propagation delay, input to Y")

    def build(self, b):
        """Runs once. Describe the analog insides with ready-made pieces."""
        bias = b.node("bias")                           # internal node, not a pin
        b.divider(self.VCC, self.GND, bias, ratio=0.5)  # stiff mid-supply bias
        b.resistor(self.A, bias, self.r_in)
        b.resistor(self.B, bias, self.r_in)
        b.capacitor(self.A, self.GND, self.c_in)
        b.capacitor(self.B, self.GND, self.c_in)

        # Analog-to-digital: watch A - B; fire when it crosses +hyst/2 or -hyst/2.
        # The crossing time is interpolated inside the step, not rounded to it.
        b.watch(self.A - self.B, high=+self.hyst / 2, low=-self.hyst / 2,
                on_change=self.input_changed)

    def input_changed(self, level, t):
        """Runs when the differential input changes state."""
        self.Y.set(level, after=self.t_pd)
```

What to notice:
- **Pins are class attributes.** `self.A` is the pin; `self.A - self.B` means "the voltage
  between them".
- **Parameters carry units and a description**, so a part prints its own data sheet table and
  every number has a source.
- **`build()` uses ready-made pieces** (resistor, capacitor, source, diode, switch, watch).
  Most parts need nothing else.

## 2. A digital-to-analog part: the AM26C31 driver (one channel)

```python
class AM26C31(Block):
    """One channel of the AM26C31 quad differential line driver. TI datasheet, phase 1."""

    A   = Digital()             # logic input
    Y   = Analog()              # non-inverting output
    Z   = Analog()              # inverting output
    VCC = Analog()
    GND = Analog()

    r_out  = Param(10.0,  "ohm", "output resistance")
    t_rise = Param(5e-9,  "s",   "output rise/fall time")
    t_pd   = Param(7e-9,  "s",   "propagation delay, A to Y/Z")

    def build(self, b):
        # A driver is a voltage source with output resistance and a set rise time.
        # Its level is "high" = near VCC, "low" = near GND.
        self.out_y = b.driver(self.Y, rail_hi=self.VCC, rail_lo=self.GND,
                              r_out=self.r_out, t_rise=self.t_rise)
        self.out_z = b.driver(self.Z, rail_hi=self.VCC, rail_lo=self.GND,
                              r_out=self.r_out, t_rise=self.t_rise)

    @Block.on(A)                    # runs on every change of pin A
    def a_changed(self, level, t):
        # .set(..., after=) also tells the solver to land a step exactly on the edge.
        self.out_y.set(level,     after=self.t_pd)
        self.out_z.set(1 - level, after=self.t_pd)
```

The block itself is the bridge between digital and analog. Wiring a digital pin straight to
an analog net is an error with a message that names the bridge block to use.

## 3. A custom nonlinear part: write the equations

When ready-made pieces aren't enough, give the current into each pin as a function of the pin
voltages, and the charge stored (for capacitance). The solver does the rest.

```python
import numpy as np

class Diode(Block):
    a = Analog()
    k = Analog()

    i_s = Param(1e-14, "A", "saturation current")
    n   = Param(1.0,   "",  "emission coefficient")
    cj  = Param(2e-12, "F", "junction capacitance")

    def current(self, v):
        """Current into each pin. v[pin] is that pin's voltage."""
        vd = v[self.a] - v[self.k]
        i = self.i_s * (np.exp(vd / (self.n * 0.02585)) - 1)
        return {self.a: i, self.k: -i}

    def charge(self, v):
        """Charge on each pin (optional). Gives capacitance and stored energy."""
        q = self.cj * (v[self.a] - v[self.k])
        return {self.a: q, self.k: -q}

    # Optional: def conductance(self, v) returns dI/dV for speed.
    # Without it the solver differentiates numerically and warns once.
```

## 4. A digital-only part: a UART source, written as a process

```python
from quirket import Block, Digital, Param
from quirket.digital import uart_frame

class UartTx(Block):
    TXD = Digital(out=True)

    baud = Param(115_200, "bit/s", "baud rate")
    data = Param(b"Hello", "",     "bytes to send")

    async def process(self):
        """Runs from t = 0, like a little program. await pauses in simulated time."""
        self.TXD.set(1)                              # idle high
        await self.delay(10 / self.baud)
        for byte in self.data:
            for bit in uart_frame(byte):            # start, 8 data bits LSB first, stop
                self.TXD.set(bit)
                await self.delay(1 / self.baud)
```

Digital levels are `0`, `1`, `Z` (not driven) and `X` (unknown). Drive strength
(open-drain, pull-ups) waits for phase 2.

## 5. A board: one RS422 channel (the M1 prototype)

```python
from quirket import Circuit
from quirket.blocks import VSource, Resistor
from quirket.bridges import TwistedPair
from quirket.digital import UartRx

board = Circuit("rs422_ch1")

# Parts. Net names in the constructor wire them, like a netlist.
board.add(VSource("V1",   p="VCC", n="GND", dc=5.0))
board.add(UartTx("TX",    TXD="TXD", baud=115_200, data=b"Hello"))
board.add(AM26C31("U1",   A="TXD", Y="TXA", Z="TXB", VCC="VCC", GND="GND"))
board.add(TwistedPair("W1", a1="TXA", b1="TXB", a2="RXA", b2="RXB",
                      length=10.0, z0=120.0, delay_per_m=5.0e-9))
board.add(Resistor("RT",  "RXA", "RXB", 120.0))         # termination
board.add(Resistor("RB1", "VCC", "RXA", 1e3))           # idle bias
board.add(Resistor("RB2", "RXB", "GND", 1e3))
board.add(AM26C32("U2",   A="RXA", B="RXB", Y="RXD", VCC="VCC", GND="GND"))
board.add(UartRx("RX",    RXD="RXD", baud=115_200))

# Equivalent, for wiring in code:  board.connect(u1.Y, w1.a1, name="TXA")

result = board.run(stop=1.2e-3, record=["TXA", "TXB", "RXA", "RXB", "RXD"])
```

`"GND"` is the reference node. Numbers are plain SI floats (`120.0` ohms, `5.0e-9` s);
`from quirket.units import k, n, p` lets you write `1*k`, `5*n` if you prefer.

## 6. Results

```python
rx = result.v("RXA") - result.v("RXB")      # a Waveform: time + values, does arithmetic
rx.plot()
result.eye(rx, bit=1 / 115_200).plot()      # eye diagram
assert result.block("RX").received == b"Hello"
print(result.eye(rx, bit=1 / 115_200).height)   # eye opening in volts
```

The same calls go in a pytest file, which is how each milestone's gate is checked:

```python
def test_open_cable_idles_receiver_high():
    board = make_channel(cable_connected=False)
    result = board.run(stop=100e-6)
    assert result.d("RXD").at(50e-6) == 1
```

## 7. RF ports (phase 3, shown for shape only)

```python
lna = board.add(SParams("LNA1", "ZX60-53LNB-S+.s2p", port1="RF_IN", port2="RF_OUT"))
```

An RF port is an analog pin with a reference impedance (50 ohm by default), so S-parameter
blocks sit on the same nets and the same timeline as everything else.

## 8. Run options

```python
board.run(stop, max_step=None, method="trap",   # "trap" or "gear2"
          reltol=1e-3, abstol_v=1e-6, abstol_i=1e-12, record=None)  # None = every net
```

## Questions for Sam

1. **Pins as class attributes** (`A = Analog()`), like in the examples. OK?
2. **Wiring style:** net names in the constructor (`AM26C31("U1", A="TXD", ...)`, reads like a
   netlist and matches KiCad import), `board.connect(...)` in code, or both? I recommend both,
   with the constructor style in examples.
3. **Numbers:** plain SI floats plus optional `k, n, p` multipliers, or also strings like
   `"17k"` and `"5n"`? I recommend floats only, so typos fail loudly.
4. **Digital processes with `async`/`await`** (section 4). OK, or would you rather write only
   `@on(pin)` callbacks?
5. **Names:** `Block`, `Circuit`, `Param`, `build`, `run`, `Waveform`. Any you'd change?
6. Anything you expected to see that isn't here?

Sign-off on this sketch (with your changes) closes phase 0.

## Resolution (2026-12-01)

Sam signed off without changes. Defaults taken:
1. Pins are class attributes.
2. Both wiring styles; examples use net names in the constructor.
3. Plain SI floats plus optional `k, n, p` multipliers; no unit strings.
4. Digital blocks may use `async` processes and `@Block.on(pin)` callbacks.
5. Names as written: `Block`, `Circuit`, `Param`, `build`, `run`, `Waveform`.
