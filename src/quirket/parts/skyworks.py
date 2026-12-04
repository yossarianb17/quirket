"""Skyworks (formerly Silicon Labs) Si5351A I2C-programmable clock generator, 10-MSOP, and the
AS169-73 SPDT switch (end of this module).

Sources: Si5351-B datasheet Rev. 1.3 (3/20) and AN619 "Manually generating an Si5351 register
map" Rev. 0.8 (3/20). Model note: vault/Shared/Models/Si5351A.md.

The block is behavioural at its pins. An I2C target at ``address`` (0x60, datasheet Sec. 5)
keeps the register map; the output frequencies follow from it with AN619's equations:

    f_VCO = f_xtal (a + b/c),  a + b/c = (P1 + 512) / 128 + P2 / (128 P3)  (Sec. 3.2)
    f_out = f_VCO / (MultiSynth ratio) / 2^R_DIV                          (Sec. 4.1.2, 4.2.2)

Each output is a square wave from VDDO into ``z_out`` (50 ohm typ at the default high drive,
datasheet Table 4). Its harmonics are RF tones: harmonic n of a 0-to-VDDO square wave of duty D
has peak open-circuit amplitude 2 VDDO / (n pi) |sin(n pi D)|, times the trapezoid factor
sinc(n f t_r) for 0-100 % edge time t_r. The run's RF envelope is solved on the carriers the
user lists in ``tones``: harmonic n of an output feeds a listed tone when n f_out is within
``tone_bw`` / 2 of it (the offset turns the phasor). Each register byte acts as it is
written: PLL lock time, the PLL reset (reg 177) and output glitches are not modelled.
"""

from __future__ import annotations

import bisect
import math

import numpy as np

from quirket.core import elements as E
from quirket.core.block import RF, Analog, Block, Digital, Param
from quirket.digital.i2c import I2CTarget

MIN_HELD = 1e-3  # s, shortest setting shown as a frequency
N_OUT = 3  # CLK0..CLK2 on the 10-MSOP
PLL_BASE = {"A": 26, "B": 34}
MS_BASE = (42, 50, 58)


# AN619 equations -----------------------------------------------------------------------------
def abc_to_p(a: int, b: int, c: int) -> tuple[int, int, int]:
    """P1, P2, P3 of a divider a + b/c (AN619 Sec. 3.2 and 4.1.2)."""
    f = (128 * b) // c
    return 128 * a + f - 512, 128 * b - c * f, c


def p_to_ratio(p1: int, p2: int, p3: int) -> float | None:
    """a + b/c from P1, P2, P3; None when P3 is 0 (unprogrammed)."""
    if p3 == 0:
        return None
    return (p1 + 512) / 128 + p2 / (128 * p3)


def p_regs(p1: int, p2: int, p3: int, r_div: int = 0, divby4: int = 0) -> list[int]:
    """The 8 register bytes of a PLL or MultiSynth block (AN619 regs 26-33 / 42-49 layout)."""
    return [(p3 >> 8) & 0xFF, p3 & 0xFF,
            ((r_div & 7) << 4) | ((divby4 & 3) << 2) | ((p1 >> 16) & 3),
            (p1 >> 8) & 0xFF, p1 & 0xFF,
            (((p3 >> 16) & 0xF) << 4) | ((p2 >> 16) & 0xF),
            (p2 >> 8) & 0xFF, p2 & 0xFF]


def _p_from(regs, base):
    r = regs[base:base + 8]
    p3 = ((r[5] >> 4) << 16) | (r[0] << 8) | r[1]
    p1 = ((r[2] & 3) << 16) | (r[3] << 8) | r[4]
    p2 = ((r[5] & 0xF) << 16) | (r[6] << 8) | r[7]
    return p1, p2, p3


def decode(regs, f_xtal: float) -> list[dict]:
    """Per output CLK0..CLK2: enabled, f (Hz), PLL, ratios, invert, drive (mA), problems."""
    out = []
    plls = {}
    for name, base in PLL_BASE.items():
        ratio = p_to_ratio(*_p_from(regs, base))
        plls[name] = None if ratio is None else f_xtal * ratio
    for n in range(N_OUT):
        ctl = regs[16 + n]
        d = {"output": f"CLK{n}", "pdn": bool(ctl >> 7 & 1), "oeb": bool(regs[3] >> n & 1),
             "inv": bool(ctl >> 4 & 1), "idrv_ma": 2 * ((ctl & 3) + 1), "src": (ctl >> 2) & 3,
             "pll": "B" if ctl >> 5 & 1 else "A", "f": 0.0, "problems": []}
        ms_n = n
        if d["src"] == 0:  # crystal straight to the R divider
            f_ms = f_xtal
            d["f_vco"] = None
        elif d["src"] == 2 and n > 0:  # MS0 shared (AN619 regs 17-19)
            ms_n = 0
            d["src"] = 3
        if d["src"] == 1:
            d["problems"].append("CLKIN source: not on the Si5351A")
            f_ms = 0.0
        elif d["src"] == 2:
            d["problems"].append("CLK0_SRC = 10b is reserved")
            f_ms = 0.0
        if d["src"] == 3:
            ms_ctl = regs[16 + ms_n]
            pll = "B" if ms_ctl >> 5 & 1 else "A"
            d["pll"] = pll
            f_vco = plls[pll]
            d["f_vco"] = f_vco
            base = MS_BASE[ms_n]
            divby4 = (regs[base + 2] >> 2) & 3
            ratio = 4.0 if divby4 == 3 else p_to_ratio(*_p_from(regs, base))
            d["ms_ratio"] = ratio
            if f_vco is None or ratio is None:
                d["problems"].append(f"PLL{pll} or MS{ms_n} not programmed")
                f_ms = 0.0
            else:
                if not 600e6 <= f_vco <= 900e6:
                    d["problems"].append(f"PLL{pll} VCO {f_vco / 1e6:.3f} MHz outside 600-900 MHz")
                if not (ratio in (4.0, 6.0, 8.0) or 8.0 < ratio <= 2048.0):
                    d["problems"].append(f"MS{ms_n} ratio {ratio:.6f} not 4, 6, 8 or 8-2048")
                f_ms = f_vco / ratio
        r_div = (regs[MS_BASE[n] + 2] >> 4) & 7
        d["r_div"] = 1 << r_div
        d["f"] = f_ms / d["r_div"]
        if d["f"] > 200e6:
            d["problems"].append(f"output {d['f'] / 1e6:.3f} MHz above 200 MHz")
        d["enabled"] = not d["pdn"] and not d["oeb"] and d["f"] > 0
        if d["pdn"] or d["oeb"]:
            d["problems"] = []  # a disabled output's settings do not matter yet
        if d["enabled"] and d["idrv_ma"] != 8:
            d["problems"].append(f"drive {d['idrv_ma']} mA: output impedance is specified only "
                                 "at the default 8 mA; modelled as 8 mA")
        out.append(d)
    return out


def square_harmonic(n: int, vpp: float, duty: float = 0.5, f: float = 0.0,
                    t_edge: float = 0.0) -> float:
    """Peak amplitude of harmonic ``n`` of a trapezoid wave swinging ``vpp``, duty ``duty``,
    fundamental ``f``, 0-100 % edge time ``t_edge``."""
    return 2 * vpp / (n * math.pi) * abs(math.sin(n * math.pi * duty)) * abs(np.sinc(n * f * t_edge))


class _ClockAmp:
    """RF source phasor of one output, per carrier, from the recorded register timeline."""

    per_tone = True

    def __init__(self, blk, n):
        self.blk, self.n = blk, n

    def corners(self):
        return [t for t, _ in self.blk._timeline]

    def __call__(self, t, fc):
        st = self.blk.state_at(t)[self.n]
        if not st["enabled"]:
            return 0j
        f, b = st["f"], self.blk
        t_edge = float(b.t_rise) / 0.6  # 20-80 % to 0-100 %
        total = 0j
        n_max = int((fc + b.tone_bw / 2) / f) if f > 0 else 0
        for h in range(max(1, n_max - 1), n_max + 1):
            off = h * f - fc
            if abs(off) > b.tone_bw / 2:
                continue
            amp = square_harmonic(h, float(b.vddo), float(b.duty), f, t_edge)
            rot = np.exp(2j * math.pi * off * t) * (np.exp(1j * math.pi * h) if st["inv"] else 1)
            total += amp * rot
        return total


class Si5351A(Block):
    """Si5351A-B, 10-MSOP: three clock outputs programmed over I2C (see the module text)."""

    category = "clock"

    VDD = Analog(number="1")
    XA = Analog(number="2")
    XB = Analog(number="3")
    SCL = Digital(number="4")
    SDA = Digital(open_drain=True, number="5")
    CLK2 = RF(number="6")
    VDDO = Analog(number="7")
    GND = Analog(number="8")
    CLK1 = RF(number="9")
    CLK0 = RF(number="10")

    address = Param(0x60, "", "7-bit I2C address (datasheet Sec. 5: 0x60 on the 10-MSOP)")
    f_xtal = Param(25e6, "Hz", "reference on XA: crystal 25 or 27 MHz, or a clock driven into XA "
                   "(datasheet Table 6, Sec. 6.6)")
    tones = Param({}, "Hz", "RF carriers to solve per output, e.g. {'CLK0': [7.04e6, 21.12e6]}; "
                  "a list applies to every output")
    tone_bw = Param(10e3, "Hz", "a harmonic feeds a listed tone when within tone_bw / 2 of it")
    z_out = Param(50.0, "ohm", "output impedance, 3.3 V VDDO, default high drive (Table 4, typ)")
    vddo = Param(3.3, "V", "output swing: VDDO (Table 3: 1.8, 2.5 or 3.3 V)")
    duty = Param(0.5, "", "duty cycle (Table 7: 45-55 % below 160 MHz)")
    t_rise = Param(1e-9, "s", "20-80 % rise / fall time, 5 pF (Table 7: 1 typ, 1.5 max ns)")
    i_dd = Param(22e-3, "A", "core supply current, 3 outputs enabled (Table 4: 22 typ, 35 max mA)")
    i_ddo = Param(2.2e-3, "A", "per output from VDDO, 5 pF load, <= 100 MHz (Table 4: 2.2 typ, "
                  "5.6 max mA)")
    reset = Param({3: 0xFF, 16: 0x80, 17: 0x80, 18: 0x80}, "",
                  "register values at power-up (assumption: outputs disabled and powered down; "
                  "the factory NVM default is not given in the sources)")

    def _tones(self, out):
        t = self.tones
        if isinstance(t, dict):
            t = t.get(out, [])
        return tuple(float(x) for x in np.atleast_1d(t)) if t is not None else ()

    def build(self, b):
        b.isource(self.VDD, self.GND, self.i_dd)
        used = [n for n in range(N_OUT) if self.pin(f"CLK{n}").connected]
        if used:
            b.isource(self.VDDO, self.GND, self.i_ddo * len(used))
        self._timeline = []
        for n in used:
            tones = self._tones(f"CLK{n}")
            b._add(E.RFPort(f"{self.name}.CLK{n}", [self.pin(f"CLK{n}").net, "GND"], self.z_out,
                            tones or None, _ClockAmp(self, n) if tones else None))

    # register map --------------------------------------------------------------------------
    async def process(self):
        self.regs = bytearray(256)
        for k, v in (self.reset or {}).items():
            self.regs[int(k)] = int(v)
        self.writes: list[tuple[float, int, int]] = []
        self._timeline = [(0.0, decode(self.regs, float(self.f_xtal)))]
        self._ptr = 0

        def on_write(byte, index, t):
            if index == 0:
                self._ptr = byte
                return True
            self.regs[self._ptr] = byte
            self.writes.append((t, self._ptr, byte))
            self._ptr = (self._ptr + 1) & 0xFF
            self._update(t)
            return True

        def on_read(index, t):
            v = 0 if self._ptr == 0 else self.regs[self._ptr]  # reg 0: device ready, PLLs locked
            self._ptr = (self._ptr + 1) & 0xFF
            return v

        self.bus = I2CTarget(self, self.SCL, self.SDA, self.address, on_write, on_read)
        self.bus.start()

    def _update(self, t):
        """Registers act as each byte is written (no latching at STOP: AN619 describes none),
        so a multi-byte divider update passes through intermediate settings."""
        state = decode(self.regs, float(self.f_xtal))

        def key(st):
            return [(s["enabled"], s["f"] if s["enabled"] else 0.0, s["inv"], s["idrv_ma"])
                    for s in st]

        if key(state) == key(self._timeline[-1][1]):
            return
        if self._timeline[-1][0] == t:
            self._timeline[-1] = (t, state)
        else:
            self._timeline.append((t, state))

    # results ---------------------------------------------------------------------------------
    def state_at(self, t: float) -> list[dict]:
        """Decoded outputs in force at time ``t`` (a register write acts at the STOP)."""
        times = [x for x, _ in self._timeline]
        return self._timeline[max(0, bisect.bisect_right(times, t) - 1)][1]

    def timeline(self) -> list[tuple[float, list[dict]]]:
        """[(t, outputs)] at power-up and at every STOP that changed an output."""
        return list(self._timeline)

    def frequency(self, output: str, t: float) -> float:
        """Frequency of ``output`` ('CLK0'..) at ``t`` (0 when disabled)."""
        st = self.state_at(t)[int(output[-1])]
        return st["f"] if st["enabled"] else 0.0

    def extra_signals(self, stop: float) -> dict:
        """Each listed tone's frequency error, at every output that makes it: the harmonic's
        frequency minus the tone (Hz), as steps. Settings held under ``MIN_HELD`` (dividers being
        rewritten byte by byte) and times the output is off are not points; the line goes on."""
        out = {}
        times = [t for t, _ in self._timeline[1:]] + [stop]
        for n in range(N_OUT):
            for tone in self._tones(f"CLK{n}"):
                ts, ys = [], []
                for (t, st), end in zip(self._timeline, times, strict=True):
                    f = st[n]["f"]
                    h = round(tone / f) if st[n]["enabled"] else 0
                    if h < 1 or abs(h * f - tone) > self.tone_bw / 2 or end - t < MIN_HELD:
                        continue
                    ts += [t, end]
                    ys += [h * f - tone] * 2
                if ts:
                    out[f"CLK{n} offset from {tone / 1e6:.9g} MHz"] = (ts, ys, "Hz")
        return out

    def problems(self, min_dwell: float = 0.0, stop: float | None = None) -> list[tuple[float, str, str]]:
        """(t, output, text) for every setting outside the datasheet ranges or the model's,
        among settings held at least ``min_dwell`` seconds (the end of the run is ``stop``;
        give it to count the last setting). Passing states while a divider is rewritten byte
        by byte last tens of microseconds; ``min_dwell`` skips them."""
        out = []
        ends = [t for t, _ in self._timeline[1:]] + [stop if stop is not None else float("inf")]
        for (t, st), end in zip(self._timeline, ends, strict=True):
            if end - t < min_dwell:
                continue
            out += [(t, s["output"], p) for s in st for p in s["problems"]]
        return out


def spdt_fit(il_db: float, iso_db: float, z0: float = 50.0) -> tuple[float, float]:
    """Series on and off resistances of an SPDT whose datasheet insertion loss and isolation
    are measured with every port in ``z0``: the off path loads the common port too, so the two
    are solved together (on the on path, |S21| = 2 v_on / 1 V source)."""
    t_on, t_off = 10 ** (-il_db / 20), 10 ** (-iso_db / 20)
    r_on, r_off = z0 * (1 / t_on - 1), z0 * (1 / t_off - 1)
    for _ in range(100):
        g = 1 / (r_on + z0) + 1 / (r_off + z0)
        v1 = (1 / z0) / (1 / z0 + g)  # common-port voltage, 1 V source behind z0
        r_on = z0 * (2 * v1 / t_on - 1)
        r_off = z0 * (2 * v1 / t_off - 1)
    return r_on, r_off


AS169_R_ON, AS169_R_OFF = spdt_fit(0.3, 25.0)


class AS169_73(Block):
    """AS169-73 PHEMT GaAs SPDT switch, 300 kHz-2.5 GHz, SOT-23-6 (Skyworks 200105 Rev. E,
    June 2006; Alpha Industries 11/99A).

    Truth table (both sheets): V1 high and V2 low connect J1-J3; V2 high and V1 low connect
    J1-J2. Pins: 1 J3, 2 GND, 3 J2, 4 V1, 5 J1 (common), 6 V2, from a third-party table (the
    sheets' pin drawing could not be read: confirmed: no); with the truth table they make V1
    select pin 1, as the fourth trial board's wiring expects. Both high or both low is not given in
    the data sheet: both paths are left open, and a spell longer than ``t_ramp`` is listed by
    :meth:`problems`.

    Each path is a switch: ``r_on`` and ``r_off`` give the insertion loss (0.3 dB typ DC-1 GHz)
    and isolation (25 dB typ) with all ports in 50 ohm (:func:`spdt_fit`: about 0.7 ohm and
    1.6 kohm), flat with frequency as the sheet states them; 10 ns rise / fall. The RF ports sit at DC 0 V and need
    blocking capacitors (the board's). Controls are logic inputs (high 3-5 V, low 0-0.2 V);
    their 20-200 uA control current is not modelled.
    """

    category = "switch"

    J3 = Analog(number="1")
    GND = Analog(number="2")
    J2 = Analog(number="3")
    V1 = Digital(number="4")
    J1 = Analog(number="5")
    V2 = Digital(number="6")

    r_on = Param(AS169_R_ON, "ohm", "series on resistance: 0.3 dB insertion loss typ, DC-1 GHz, "
                 "all ports 50 ohm (200105E; spdt_fit)")
    r_off = Param(AS169_R_OFF, "ohm", "series off resistance: 25 dB isolation typ, DC-1 GHz "
                  "(11/99A; spdt_fit)")
    t_ramp = Param(10e-9, "s", "rise / fall time 10 ns (11/99A)")
    v_ih = Param(3.0, "V", "control high, 3-5 V (11/99A)")
    v_il = Param(0.2, "V", "control low, 0-0.2 V (11/99A)")

    def build(self, b):
        self.sw2 = b.switch(self.J1, self.J2, self.r_on, self.r_off, self.t_ramp, init=0)
        self.sw3 = b.switch(self.J1, self.J3, self.r_on, self.r_off, self.t_ramp, init=0)
        self._problems: list[tuple[float, str, str]] = []
        self._bad = None

    def _update(self, level=None, t=None):
        v1, v2 = self.V1.value, self.V2.value
        h1, h2 = v1 in (1, "H"), v2 in (1, "H")
        l1, l2 = v1 in (0, "L"), v2 in (0, "L")
        self.sw3.set(int(h1 and l2))
        self.sw2.set(int(h2 and l1))
        t = self._kernel.now if t is None else t
        bad = not ((h1 and l2) or (h2 and l1))
        if bad and self._bad is None:
            self._bad = (t, f"V1 {v1}, V2 {v2}")
        elif not bad and self._bad is not None:
            self._close(t)

    def _close(self, t):
        t0, what = self._bad
        self._bad = None
        if t - t0 > self.t_ramp:  # shorter: a gate's skew between the two controls
            self._problems.append((t0, "", (f"{what} for {(t - t0) * 1e9:.0f} ns: no path "
                                   "given by the data sheet (both open)")))

    def handlers(self):
        yield from super().handlers()
        yield "V1", self._update
        yield "V2", self._update

    async def process(self):
        self._update()

    def problems(self):
        """Times the controls gave no path for longer than ``t_ramp`` (an open state at the
        end of the run is listed as lasting to the last event)."""
        out = list(self._problems)
        if self._bad is not None and self._kernel is not None:
            t0, what = self._bad
            out.append((t0, "", f"{what} from here on: no path given by the data sheet"))
        return out
