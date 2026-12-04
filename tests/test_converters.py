"""Generic ADC and DAC part types (quirket.parts.converters), checked against the ideal
converter formulas: quantisation SNR 6.02 N + 1.76 dB, noise adding as rms, code centres,
DAC levels and slew. Decision: vault/Milestones/M8-mixed-signal/Decisions/Parts - converters.md."""

import math

import numpy as np
import pytest

from quirket import Block, Bus, Circuit, Digital
from quirket.blocks import Resistor, SineSource, VSource
from quirket.parts.converters import ADC, DAC


class Clock(Block):
    CLK = Digital(out=True)

    def __init__(self, name, period=1e-6, **kw):
        super().__init__(name, **kw)
        self.period = period

    async def process(self):
        lv = 0
        while True:
            self.CLK.set(lv)
            lv ^= 1
            await self.delay(self.period / 2)


def _sine_adc(bits=12, noise=0.0, n=1024, cycles=67, fs=1e6, clocked=False, **kw):
    """Coherent sine at -0.1 dBFS into a bipolar ADC with 1 V full scale."""
    f = cycles * fs / n
    amp = 0.99
    src = SineSource("SIG", p="ain", n="GND", f=f, z0=50.0)
    src._params["p_dbm"] = 10 * math.log10((amp / 2) ** 2 / (2 * 50.0 * 1e-3))
    c = Circuit("adc")
    c.add(src)
    if clocked:
        c.add(Clock("CK", CLK="clk", period=1 / fs))
        c.add(ADC("U1", AINP="ain", CLK="clk", bits=bits, vref=1.0, span="bipolar",
                  noise=noise, **kw))
    else:
        c.add(ADC("U1", AINP="ain", bits=bits, vref=1.0, span="bipolar", fs=fs, noise=noise,
                  t_aperture=0.1 / fs, **kw))
    c.run(n / fs + 0.5 / fs)
    return c, amp


def _snr(codes, cycles):
    x = np.asarray(codes, dtype=float)
    x = x - x.mean()
    spec = np.abs(np.fft.rfft(x)) ** 2
    sig = spec[cycles]
    return 10 * np.log10(sig / (spec[1:].sum() - sig))


@pytest.mark.parametrize("bits", [8, 12])
def test_adc_quantisation_snr(bits):
    c, amp = _sine_adc(bits=bits)
    codes = [s[2] for s in c.blocks["U1"].samples][:1024]
    ideal = 6.02 * bits + 1.76 + 20 * math.log10(amp)
    assert _snr(codes, 67) == pytest.approx(ideal, abs=1.0)


def test_adc_input_noise_adds_as_rms():
    c, amp = _sine_adc(bits=12, noise=2.0)
    codes = [s[2] for s in c.blocks["U1"].samples][:1024]
    lsb2 = 1.0
    sig = (amp * 2**12 / 2) ** 2 / 2
    ideal = 10 * math.log10(sig / (lsb2 / 12 + 4.0))
    assert _snr(codes, 67) == pytest.approx(ideal, abs=1.0)


def test_adc_samples_on_its_clock_with_exact_input_reads():
    c, amp = _sine_adc(bits=16, clocked=True, n=256, cycles=7)
    s = c.blocks["U1"].samples
    t = np.array([x[0] for x in s])
    assert np.allclose(np.diff(t), 1e-6)
    f = 7e6 / 256
    v_true = amp * np.sin(2 * np.pi * f * t)
    assert np.max(np.abs(np.array([x[1] for x in s]) - v_true)) < 1e-6


def test_adc_codes_offset_gain_inl_and_coding():
    a = ADC("U", bits=10, vref=2.0, span="unipolar")
    lsb = 2.0 / 1024
    assert a.code_of(0.0, 2.0) == 0
    assert a.code_of(100.2 * lsb, 2.0) == 100
    assert a.code_of(5.0, 2.0) == 1023
    a = ADC("U", bits=10, vref=2.0, offset=3.0, inl=2.0)
    assert a.code_of(512 * lsb, 2.0) == 512 + 3 + 2
    assert a.code_of(0.0, 2.0) == 3
    b = ADC("U", bits=8, vref=1.0, span="bipolar", coding="twos")
    assert b.code_of(0.0, 1.0) == 0
    assert b.code_of(-1.0, 1.0) == -128
    assert b.code_of(0.999, 1.0) == 127
    assert b.volts_of(64, 1.0) == pytest.approx(0.5)


class Codes(Block):
    OUT = Bus()

    def __init__(self, name, codes=(), dt=2e-6, **kw):
        super().__init__(name, **kw)
        self.codes, self.dt = codes, dt

    async def process(self):
        for code in self.codes:
            await self.delay(self.dt)
            self.OUT.send(code)


def _dac(codes, r_load=None, **kw):
    c = Circuit("dac")
    c.add(VSource("VR", p="vref", n="GND", dc=2.5))
    c.add(Codes("SRC", OUT="codes", codes=codes))
    c.add(DAC("U2", VOUT="out", VREFH="vref", VREFL="GND", IN="codes", **kw))
    if r_load:
        c.add(Resistor("RL", a="out", b="GND", value=r_load))
    res = c.run(2e-6 * (len(codes) + 1))
    return c, res


def test_dac_levels_follow_the_codes():
    codes = [0, 1, 1000, 2048, 4095]
    _, res = _dac(codes, bits=12, t_settle=0.2e-6)
    v = res.v("out")
    for k, code in enumerate(codes):
        t = 2e-6 * (k + 2) - 1e-9  # settled, just before the next code
        assert v.at(t) == pytest.approx(2.5 * code / 4096, abs=1e-6)


def test_dac_output_resistance_divides_into_a_load():
    _, res = _dac([4095], r_load=1e3, bits=12, r_out=10.0)
    assert res.v("out").at(3.9e-6) == pytest.approx(2.5 * 4095 / 4096 * 1e3 / 1010, rel=1e-5)


def test_dac_slews_full_scale_in_t_settle():
    _, res = _dac([4095], bits=12, t_settle=1e-6)
    v = res.v("out")
    t50 = v.crossings(2.5 * 4095 / 4096 / 2, +1)[0]
    assert t50 - 2e-6 == pytest.approx(0.5e-6 * 4095 / 4096, abs=2e-9)


def test_dac_with_ldac_loads_on_the_edge():
    c = Circuit("dac")
    c.add(VSource("VR", p="vref", n="GND", dc=2.5))
    c.add(Codes("SRC", OUT="codes", codes=[2048]))
    c.add(Clock("LD", CLK="ld", period=5e-6))  # rises at 2.5 us
    c.add(DAC("U2", VOUT="out", VREFH="vref", VREFL="GND", IN="codes", LDAC="ld",
              t_settle=1e-9))
    res = c.run(4e-6)
    v = res.v("out")
    assert v.at(2.4e-6) == pytest.approx(0.0, abs=1e-6)
    assert v.at(2.6e-6) == pytest.approx(1.25, abs=1e-6)


class Passthrough(Block):
    """A stand-in for logic between the converters: every sample code to the DAC."""

    IN = Bus()
    OUT = Bus()

    @Block.on(IN)
    def _s(self, txn, t):
        self.OUT.send(txn.data + 2048)


def test_adc_to_logic_to_dac_loop_reproduces_the_input():
    c = Circuit("loop")
    c.add(VSource("VR", p="vref", n="GND", dc=1.0))
    src = SineSource("SIG", p="ain", n="GND", f=10e3, z0=50.0)
    src._params["p_dbm"] = 10 * math.log10((0.9 / 2) ** 2 / (2 * 50.0 * 1e-3))
    c.add(src)
    c.add(ADC("U1", AINP="ain", VREF="vref", OUT="s", bits=12, span="bipolar", coding="twos",
              fs=1e6, latency=0.5e-6))
    c.add(Passthrough("F", IN="s", OUT="d"))
    c.add(DAC("U2", VOUT="out", VREFH="vref", VREFL="GND", IN="d", bits=12, t_settle=1e-9))
    res = c.run(200e-6)
    # the DAC shows the code for x at 0.5 us later, on 0..1 V: (x + 1) / 2
    t = np.linspace(20e-6, 199e-6, 500)
    want = (0.9 * np.sin(2 * np.pi * 10e3 * (t - 0.5e-6 - 0.5e-6)) + 1) / 2
    err = np.abs(np.interp(t, res.v("out").t, res.v("out").y) - want)
    # sample-and-hold of a 10 kHz sine at 1 MHz moves up to 2 pi f A dt = 28 mV between codes
    assert np.max(err) < 0.03
    assert np.median(err) < 0.016
