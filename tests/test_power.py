"""Parts need their supply (issue #58): logic outputs are unknown below a part's lowest
operating VCC (``Powered``) and come back when it returns; an RF switch is all off below its
VDD range. References: SN74LVC1G14 VCC 1.65-5.5 V (TI SCES218AA, recommended operating
conditions), SN74LVC1G00 1.65-5.5 V (SCES212AC), QPC6044 VDD 2.7-5.5 V (Qorvo Rev. J p. 3);
the crossing times are checked against the ramps by hand (1 ps).
Decision: vault/Milestones/M8-mixed-signal/Decisions/Parts - supply behaviour.md."""

import numpy as np
import pytest

from quirket import Block, Circuit, Digital
from quirket.blocks import Resistor, VSource
from quirket.core.block import Analog, Param, Powered
from quirket.digital import Pattern
from quirket.parts.qorvo import QPC6044
from quirket.parts.ti import SN74LVC1G00, SN74LVC1G14
from quirket.rf.blocks import RFLoad, RFSource, SPnT

RAMP = [(0, 0.0), (1e-6, 0.0), (2e-6, 3.3)]  # 1.65 V at 1.5 us, 2.7 V at 1.818 us


def inverter(vcc, a=0.0, **kw):
    c = Circuit("inv")
    c.add(VSource("VCC", "VCC", "GND", **({"pwl": vcc} if isinstance(vcc, list) else {"dc": vcc})))
    c.add(VSource("VIN", "A", "GND", **({"pwl": a} if isinstance(a, list) else {"dc": a})))
    c.add(SN74LVC1G14("U1", A="A", Y="Y", VCC="VCC", GND="GND", **kw))
    return c


def test_the_issue_case_unpowered_inverter_and_switch():
    """VCC at 0 V: the inverter's Y is unknown, not 1, and the switch it drives is all off."""
    c = inverter(0.0)
    c.add(QPC6044("U2", rfc="RFC", rf1="R1", rf2="R2", rf3="R3", rf4="R4", c1="Y", c2="Y"))
    c.add(RFSource("S", out="RFC", f=450e6, p_dbm=0.0))
    for k in range(1, 5):
        c.add(RFLoad(f"L{k}", inp=f"R{k}"))
    r = c.run(2e-6, rf_points=21)
    assert r.d("Y").at(2e-6) == "X"
    for k in range(1, 5):
        assert r.rf.gain_db(f"R{k}", "S").at(2e-6) < -60


def test_outputs_valid_only_above_vcc_min():
    """VCC ramps 0 to 3.3 V: Y unknown until VCC passes 1.65 V, then the inverse of A."""
    r = inverter(RAMP).run(3e-6, max_step=10e-9)
    ev = r.d("Y").events
    assert ev[0] == (0.0, "X")
    t_on, level = ev[1]
    assert level == 1 and t_on == pytest.approx(1.5e-6, abs=1e-12)
    assert r.d("Y").at(1.49e-6) == "X" and r.d("Y").at(3e-6) == 1


def test_brown_out_and_what_the_logic_did_meanwhile():
    """VCC dips to 1 V for 1 us while A goes high: Y unknown in the dip, then low (A's
    inverse) when VCC returns, not the level it had before the dip."""
    vcc = [(0, 3.3), (1e-6, 3.3), (1.1e-6, 1.0), (2e-6, 1.0), (2.1e-6, 3.3)]
    a = [(0, 0.0), (1.5e-6, 0.0), (1.51e-6, 3.3)]
    r = inverter(vcc, a).run(3e-6, max_step=5e-9)
    y = r.d("Y")
    assert y.at(0.9e-6) == 1
    assert y.at(1.3e-6) == "X" and y.at(1.9e-6) == "X"
    assert y.at(2.5e-6) == 0
    down = 1e-6 + 0.1e-6 * (3.3 - 1.65) / 2.3
    up = 2e-6 + 0.1e-6 * (1.65 - 1.0) / 2.3
    assert [round(t, 12) for t, _ in y.events[1:]] == pytest.approx([down, up], abs=1e-12)


@pytest.mark.parametrize(("off", "want"), [("0", 0), ("Z", "Z")])
def test_unpowered_level_is_the_part_s_choice(off, want):
    assert inverter(0.0, unpowered=off).run(1e-6).d("Y").at(1e-6) == want


def test_bad_unpowered_level():
    with pytest.raises(ValueError, match="unpowered is X, 0 or Z"):
        inverter(0.0, unpowered="1").run(1e-6)


def test_hysteresis():
    """Powered again only above vcc_min + vcc_hyst."""
    r = inverter(RAMP, vcc_hyst=0.33).run(3e-6, max_step=10e-9)
    assert r.d("Y").events[1][0] == pytest.approx(1e-6 + (1.98 / 3.3) * 1e-6, abs=1e-12)


def test_not_modelled_without_vcc_min_or_a_supply_voltage():
    """vcc_min None: always powered (as before). A VCC net nothing analog touches has no
    voltage to read: also powered."""
    assert inverter(0.0, vcc_min=None).run(1e-6).d("Y").at(1e-6) == 1
    c = Circuit("nosupply")
    c.add(VSource("VIN", "A", "GND", dc=0.0))
    c.add(SN74LVC1G14("U1", A="A", Y="Y", VCC="V3", GND="GND"))
    assert c.run(1e-6).d("Y").at(1e-6) == 1


def test_combinational_gate():
    c = Circuit("nand")
    c.add(VSource("VCC", "VCC", "GND", pwl=RAMP))
    c.add(Pattern("PA", OUT="A", init=1, times=(), levels=()))
    c.add(Pattern("PB", OUT="B", init=1, times=(), levels=()))
    c.add(SN74LVC1G00("U1", A="A", B="B", Y="Y", VCC="VCC", GND="GND"))
    r = c.run(3e-6, max_step=10e-9)
    assert r.d("Y").at(1e-6) == "X" and r.d("Y").at(3e-6) == 0


class Counter(Powered, Block):
    """A user's own part: a 2 MHz toggle whose state does not survive losing power."""

    Q = Digital(out=True)
    VDD = Analog()
    VSS = Analog()
    POWER = ("VDD", "VSS")
    vcc_min = Param(2.0, "V", "assumed for the test")

    async def process(self):
        self.q = 0
        while True:
            self.Q.set(self.q)
            await self.delay(0.25e-6)
            self.q = 1 - self.q

    def on_power(self, powered, t):
        if powered:
            self.q = 0
            self._wanted.clear()
        super().on_power(powered, t)


def test_a_user_part_declares_its_supply():
    """Any block takes the behaviour: Powered first, POWER naming its pins; its own on_power
    decides what survives (here nothing: unknown until it next drives)."""
    c = Circuit("user")
    c.add(VSource("V", "VDD", "GND", pwl=[(0, 3.3), (1e-6, 3.3), (1.01e-6, 0.0),
                                          (1.5e-6, 0.0), (1.51e-6, 3.3)]))
    c.add(Resistor("R", "VDD", "GND", 1e3))
    c.add(Counter("U1", Q="Q", VDD="VDD", VSS="GND"))
    r = c.run(2.5e-6, max_step=5e-9)
    q = r.d("Q")
    assert q.at(0.1e-6) == 0 and q.at(0.3e-6) == 1
    assert q.at(1.2e-6) == "X"
    assert q.at(1.55e-6) == "X"  # back on, but its state was lost: unknown until it drives
    assert q.at(1.8e-6) in (0, 1)


def test_generic_switch_has_a_supply_pin():
    """SPnT(..., vdd=NET, vdd_min=V): all throws off below vdd_min, then the control's throw
    (moving over t_switch as any change)."""
    c = Circuit("sw")
    c.add(VSource("V", "VDD", "GND", pwl=[(0, 0.0), (1e-6, 3.0)]))
    c.add(Pattern("P", OUT="SEL", init=0, times=(), levels=()))
    c.add(RFSource("SRC", out="IN", f=2e9, p_dbm=0.0))
    c.add(SPnT("SW", throws=2, controls=1, table={(0,): 1, (1,): 2}, rfc="IN", rf1="O1",
               rf2="O2", c1="SEL", vdd="VDD", vdd_min=1.5, t_switch=10e-9))
    c.add(RFLoad("L1", inp="O1"))
    c.add(RFLoad("L2", inp="O2"))
    r = c.run(2e-6, rf_points=401)
    g = r.rf.gain_db("O1", "SRC")
    assert g.at(0.45e-6) == pytest.approx(-30.0, abs=1e-6)
    assert g.at(0.6e-6) == pytest.approx(-0.5, abs=0.05)
    assert "vdd" in type(c.blocks["SW"]).pins() and type(c.blocks["SW"]).pins()["vdd"].number == "5"
    assert np.isfinite(g.y).all()
