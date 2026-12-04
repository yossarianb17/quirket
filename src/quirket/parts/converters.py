"""Generic data converters: :class:`ADC` and :class:`DAC`, defined by their data sheet figures.

Both are part types to build a catalog part on: a part fills the parameters from its data sheet
(and cites it) and, where its interface matters at pin level, adds a transactor for its serial
or parallel port. The converter core talks transaction-level (``Bus`` pins, one transfer per
sample or code), so a sample stream into an FPGA model costs the analog solve nothing.

ADC: samples ``AINP - AINN`` (``AINN`` unconnected: ground) on each rising ``CLK`` edge, or at
``fs`` when ``CLK`` is unconnected, delayed by ``t_aperture``. The reading is exact at that
instant (the engine solves the analog step there). Full scale is ``VREF`` (the pin's voltage
at the sample, or the ``vref`` parameter when the pin is unconnected); ``span`` "unipolar" is
0..FS, "bipolar" is -FS..+FS. Offset, gain error, input-referred noise (rms, in LSB, seeded),
a static INL bow (peak, LSB, a parabola zero at both ends) and the input's R and C to ground
are modelled. Each code goes out on ``OUT`` as a transfer of kind "sample" (``data`` the code,
``meta`` volts and the sample time), ``latency`` after the sample. Not modelled: sampling
kickback (switched-capacitor charge), aperture jitter (use a jittered clock), bandwidth of the
front end beyond ``c_in``, DNL other than through INL, missing codes, overrange flags.

DAC: each transfer on ``IN`` (``data`` an int code) sets the output, at once or on the next
rising ``LDAC`` edge when ``LDAC`` is connected (a latch). ``VOUT = VREFL + (VREFH - VREFL) x
(code + offset) / 2^bits x (1 + gain_err)`` behind ``r_out``, slewing full scale in
``t_settle`` (the core driver stage, so current comes from the reference pins). Not modelled:
glitch energy, INL/DNL, output noise, amplifier swing limits.
"""

from __future__ import annotations

import numpy as np

from quirket.core.block import Analog, Block, Bus, Digital, Param


class ADC(Block):
    """Generic N-bit ADC (module notes). Pins: AINP, AINN, VREF, GND (analog), CLK (digital
    in), OUT (Bus: one "sample" transfer per conversion)."""

    category = "converter"
    AINP = Analog()
    AINN = Analog()
    VREF = Analog()
    GND = Analog()
    CLK = Digital()
    OUT = Bus()

    bits = Param(12, "", "resolution")
    vref = Param(2.5, "V", "full scale when the VREF pin is unconnected")
    span = Param("unipolar", "", "'unipolar' 0..FS or 'bipolar' -FS..+FS")
    coding = Param("binary", "", "'binary' (straight / offset binary) or 'twos' (two's complement)")
    fs = Param(1e6, "Hz", "sample rate when CLK is unconnected")
    t_aperture = Param(0.0, "s", "sampling instant after the CLK edge")
    latency = Param(0.0, "s", "time from the sample to the code on OUT (pipeline, conversion)")
    offset = Param(0.0, "LSB", "offset error")
    gain_err = Param(0.0, "", "gain error (fraction of full scale)")
    noise = Param(0.0, "LSB", "input-referred noise, rms")
    inl = Param(0.0, "LSB", "integral nonlinearity, peak of a bow zero at both ends")
    r_in = Param(0.0, "ohm", "input resistance to GND (0: none)")
    c_in = Param(0.0, "F", "input capacitance to GND")
    seed = Param(1, "", "noise seed")

    def build(self, b):
        if float(self.r_in) > 0:
            b.resistor(self.AINP, self.GND, float(self.r_in))
        if float(self.c_in) > 0:
            b.capacitor(self.AINP, self.GND, float(self.c_in))
        self.samples: list[tuple[float, float, int]] = []  # (t, volts in, code)
        self._rng = np.random.default_rng(int(self.seed))

    # the quantiser, on its own so a part or a test can call it ---------------------------
    def full_scale(self) -> float:
        v = self.voltage(self.VREF) if self.VREF.connected else None
        return float(self.vref) if v is None else float(v) - self._v(self.GND)

    def _v(self, pin) -> float:
        if not pin.connected:
            return 0.0
        v = self.voltage(pin)
        return 0.0 if v is None else float(v)

    def code_of(self, v: float, fs: float | None = None) -> int:
        """The code for input ``v`` volts at full scale ``fs`` (noise drawn here)."""
        n = int(self.bits)
        fs = self.full_scale() if fs is None else fs
        bipolar = self.span == "bipolar"
        lo = -fs if bipolar else 0.0
        width = (2 * fs if bipolar else fs) / 2**n
        x = (v - lo) / width * (1.0 + float(self.gain_err)) + float(self.offset)
        u = min(max(x / 2**n, 0.0), 1.0)
        x += 4.0 * float(self.inl) * u * (1.0 - u)
        if float(self.noise) > 0:
            x += float(self.noise) * self._rng.standard_normal()
        code = int(min(max(np.floor(x + 0.5), 0), 2**n - 1))
        if bipolar and self.coding == "twos":
            code = code - 2 ** (n - 1)
        return code

    def volts_of(self, code: int, fs: float | None = None) -> float:
        """The ideal input voltage at the centre of ``code`` (inverse of an ideal ADC)."""
        n = int(self.bits)
        fs = float(self.vref) if fs is None else fs
        bipolar = self.span == "bipolar"
        if bipolar and self.coding == "twos":
            code = code + 2 ** (n - 1)
        lo = -fs if bipolar else 0.0
        return lo + code * (2 * fs if bipolar else fs) / 2**n

    def _sample(self, t):
        v = self._v(self.AINP) - self._v(self.AINN)
        code = self.code_of(v)
        self.samples.append((t, v, code))
        if self.OUT.connected:
            self.OUT.send(code, kind="sample", duration=float(self.latency), volts=v,
                          t_sample=t)

    @Block.on(CLK)
    def _clk(self, level, t):
        if level != 1:
            return
        if float(self.t_aperture) > 0:
            self._kernel.schedule(t + float(self.t_aperture),
                                  lambda: self._sample(self._kernel.now))
        else:
            self._sample(t)

    async def process(self):
        if self.CLK.connected:
            return
        period = 1.0 / float(self.fs)
        if float(self.t_aperture) > 0:
            await self.delay(float(self.t_aperture))
        while True:
            self._sample(self.now)
            await self.delay(period)

    def extra_signals(self, stop):
        if not self.samples:
            return {}
        t = np.array([s[0] for s in self.samples])
        return {"code": (t, np.array([s[2] for s in self.samples], dtype=float), ""),
                "input": (t, np.array([s[1] for s in self.samples]), "V")}


class DAC(Block):
    """Generic N-bit DAC (module notes). Pins: VOUT, VREFH, VREFL (analog), IN (Bus: codes),
    LDAC (digital in: load on the rising edge; unconnected, a code loads when it arrives)."""

    category = "converter"
    VOUT = Analog()
    VREFH = Analog()
    VREFL = Analog()
    IN = Bus()
    LDAC = Digital()

    bits = Param(12, "", "resolution")
    init = Param(0, "", "code at power-up")
    r_out = Param(1.0, "ohm", "output resistance")
    t_settle = Param(1e-6, "s", "time to slew full scale")
    offset = Param(0.0, "LSB", "offset error")
    gain_err = Param(0.0, "", "gain error (fraction of full scale)")

    def build(self, b):
        self.code = int(self.init)
        self._pending = None
        self.out = b.driver(self.VOUT, rail_hi=self.VREFH, rail_lo=self.VREFL,
                            r_up=float(self.r_out), r_dn=float(self.r_out),
                            t_rise=max(1e-15, float(self.t_settle)),
                            init=self.fraction(self.code))
        self.history: list[tuple[float, int]] = [(0.0, self.code)]

    def fraction(self, code: int) -> float:
        n = int(self.bits)
        code = min(max(int(code), 0), 2**n - 1)
        return min(max((code + float(self.offset)) / 2**n * (1.0 + float(self.gain_err)), 0.0),
                   1.0)

    def _load(self, code, t):
        self.code = int(code)
        self.out.to(self.fraction(self.code))
        self.history.append((t, self.code))

    @Block.on(IN)
    def _in(self, txn, t):
        if self.LDAC.connected:
            self._pending = txn.data
        else:
            self._load(txn.data, t)

    @Block.on(LDAC)
    def _ldac(self, level, t):
        if level == 1 and self._pending is not None:
            self._load(self._pending, t)
            self._pending = None

    def extra_signals(self, stop):
        t = np.array([h[0] for h in self.history] + [stop])
        c = np.array([h[1] for h in self.history] + [self.history[-1][1]], dtype=float)
        return {"code": (t, c, "")}
