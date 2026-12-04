"""Vishay Siliconix parts.

DG449 (high-voltage single SPDT analog switch, SOT23-8): document 73897, S11-0097-Rev. B,
24-Jan-11. Model note: vault/Shared/Models/Audio and op-amps.md.
"""

from __future__ import annotations

from quirket.core.block import Analog, Block, Digital, Param


class DG449(Block):
    """DG449 SPDT analog switch, SOT23-8 (73897 Rev. B p.1: 1 COM, 2 NC, 3 GND, 4 V+, 5 no
    connection, 6 IN, 7 V-, 8 NO). IN low: COM-NC on; IN high: COM-NO on (truth table p.1).

    Each throw is a switch of ``r_on`` (single 12 V supply: 67 ohm typ, 85 max at 25 C; dual
    +-15 V: 38 typ), closing ``t_on`` and opening ``t_off`` after IN changes (12 V single:
    133 / 58 ns typ); off capacitance on NO / NC 8 pF, COM on capacitance 18 pF (typ, 1 MHz).
    IN reads VINH 2.4 V / VINL 0.8 V. Not modelled: r_on's change with signal voltage and
    supply (``r_on`` is the 12 V single-supply figure: give the +-15 V one where it applies),
    charge injection (6 pC at 12 V), leakage, the analog range limit at the rails."""
    confidence = "datasheet typ"

    category = "switch"
    COM = Analog(number="1")
    NC = Analog(number="2")
    GND = Analog(number="3")
    VPOS = Analog(number="4")
    IN = Digital(number="6")
    VNEG = Analog(number="7")
    NO = Analog(number="8")

    r_on = Param(67.0, "ohm", "on resistance, V+ 12 V single supply, typ (73897 Rev. B p.2)")
    t_on = Param(133e-9, "s", "turn-on time, 12 V single, typ (73897 Rev. B p.3)")
    t_off = Param(58e-9, "s", "turn-off time, 12 V single, typ (73897 Rev. B p.3)")
    c_off = Param(8e-12, "F", "NO / NC off capacitance, typ (73897 Rev. B p.2)")
    c_com = Param(18e-12, "F", "COM on capacitance, typ (73897 Rev. B p.2)")
    v_ih = Param(2.4, "V", "VINH min (73897 Rev. B p.2)")
    v_il = Param(0.8, "V", "VINL max (73897 Rev. B p.2)")
    t_ramp = Param(5e-9, "s", "switch ramp once it moves (a model choice)")

    def build(self, b):
        self.sw = {}
        for k in ("NC", "NO"):
            p = self.pin(k)
            if p.connected:
                b.capacitor(p, self.GND, float(self.c_off))
                self.sw[k] = b.switch(self.COM, p, float(self.r_on), t_ramp=float(self.t_ramp),
                                      init=1 if k == "NC" else 0)
        b.capacitor(self.COM, self.GND, float(self.c_com))

    def handlers(self):
        yield from super().handlers()
        yield "IN", lambda lv, t: self._update()

    async def process(self):
        self._update()

    def _update(self):
        if self._kernel is None:
            return
        lv = self.IN.value
        hi = 1 if lv in (1, "H") else 0 if lv in (0, "L") else None
        if hi is None:
            return
        on, off = ("NO", "NC") if hi else ("NC", "NO")
        if off in self.sw:
            self.sw[off].set(0, after=float(self.t_off))
        if on in self.sw:
            self.sw[on].set(1, after=float(self.t_on))
