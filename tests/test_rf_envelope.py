"""M6 stage B1: circuit envelope (quasi-static). Gated checks live in validation/m6b_checks.py."""

import numpy as np
import pytest

from quirket import Block, Circuit, Digital
from quirket.blocks import Capacitor, Inductor, Resistor, VSource
from quirket.rf import Network
from quirket.rf.blocks import RFAmp, RFLoad, RFSource, SPnT, throw_matrix


class Toggle(Block):
    a = Digital(out=True)

    async def process(self):
        self.a.set(0)
        await self.delay(1e-6)
        self.a.set(1)


def spdt(t_switch=100e-9):
    c = Circuit("spdt")
    c.add(Toggle("CTL", a="SEL"))
    c.add(RFSource("SRC", out="IN", f=2e9, p_dbm=0.0))
    c.add(SPnT("SW", throws=2, controls=1, table={(0,): 1, (1,): 2}, rfc="IN", rf1="O1",
               rf2="O2", c1="SEL", il_db=0.5, iso_db=30.0, rl_db=20.0, t_switch=t_switch))
    c.add(RFLoad("L1", inp="O1"))
    c.add(RFLoad("L2", inp="O2"))
    return c


def test_switch_follows_logic_with_switching_time():
    r = spdt().run(2e-6, rf_points=201)
    s1, s2 = throw_matrix(2, 1, 0.5, 30, 20), throw_matrix(2, 2, 0.5, 30, 20)
    db = lambda x: 20 * np.log10(abs(x))
    assert r.rf.gain_db("O1", "SRC").at(0.5e-6) == pytest.approx(db(s1[1, 0]), abs=1e-6)
    assert r.rf.gain_db("O2", "SRC").at(0.5e-6) == pytest.approx(-30.0, abs=1e-6)
    assert r.rf.gain_db("O2", "SRC").at(1.5e-6) == pytest.approx(db(s2[2, 0]), abs=1e-6)
    mid = 0.5 * (s1 + s2)
    assert r.rf.gain_db("O1", "SRC").at(1.05e-6) == pytest.approx(db(mid[1, 0]), abs=1e-6)
    # available power 0 dBm, so dBm at a matched load equals the gain
    assert r.rf.dbm("O1").at(0.5e-6) == pytest.approx(db(s1[1, 0]), abs=1e-6)


def test_snapshot_ports_default_to_sources_and_loads():
    r = spdt().run(2e-6, rf_points=51)
    n = r.rf.snapshot(1.5e-6, [1e9, 2e9])
    assert n.n_ports == 3
    assert np.allclose(n.s[0], throw_matrix(2, 2, 0.5, 30, 20), atol=1e-9)
    assert np.allclose(r.rf.snapshot(0.0, [2e9]).s[0], throw_matrix(2, 1, 0.5, 30, 20),
                       atol=1e-9)


def test_source_power_steps_and_lumped_match_is_rf_side():
    c = Circuit("lc")
    c.add(RFSource("SRC", out="IN", f=1e9, p_dbm=[(0, None), (1e-7, None), (1e-7 + 1e-9, -10)]))
    c.add(Inductor("L1", "IN", "OUT", 1e-9))  # passives join the RF domain
    c.add(Capacitor("C1", "OUT", "GND", 0.1e-12))
    c.add(RFLoad("L", inp="OUT"))
    c.add(VSource("V", "VCC", "GND", dc=3.3))  # the transient side runs on its own
    c.add(Resistor("R", "VCC", "GND", 1e3))
    r = c.run(2e-7, rf_points=21)
    assert r.v("VCC").at(1e-7) == pytest.approx(3.3)
    assert r.rf.available_dbm("SRC").at(5e-8) < -200
    assert r.rf.available_dbm("SRC").at(1.5e-7) == pytest.approx(-10.0)
    s21 = r.rf.snapshot(0.0, [1e9]).s[0, 1, 0]
    assert r.rf.gain_db("OUT", "SRC").at(1.5e-7) == pytest.approx(20 * np.log10(abs(s21)))
    w = r.rf.demodulate("OUT", np.array([1.5e-7]))
    assert abs(w[0]) <= abs(r.rf.phasor("OUT")[-1]) + 1e-12


def test_amp_gain_follows_supply():
    f = np.array([1e9, 3e9])
    s = np.zeros((2, 2, 2), complex)
    s[:, 1, 0] = 10.0
    c = Circuit("amp")
    c.add(VSource("VS", "VDD", "GND", pwl=[(0, 0), (1e-6, 0), (2e-6, 5.0)]))
    c.add(RFSource("SRC", out="A", f=2e9, p_dbm=-30))
    c.add(RFAmp("U1", Network(f, s), inp="A", out="B", vdd="VDD", v_on=4.0, v_off=2.0,
                s21_off_db=-40.0, idd=40e-3))
    c.add(RFLoad("L", inp="B"))
    r = c.run(3e-6, rf_points=301)
    g = r.rf.gain_db("B", "SRC")
    assert g.at(0.5e-6) == pytest.approx(-40.0, abs=1e-6)
    assert g.at(2.5e-6) == pytest.approx(20.0, abs=1e-6)
    k = 0.5  # VDD 3 V at 1.6 us: half way between v_off and v_on
    assert g.at(1.6e-6) == pytest.approx(20 * np.log10(0.01 + k * (10 - 0.01)), abs=1e-3)
    assert -r.i("VS").at(2.5e-6) == pytest.approx(5.0 / (4.0 / 40e-3), rel=1e-6)


def lc_filter(f, name="lc"):
    c = Circuit(name)
    c.add(RFSource("SRC", out="IN", f=f, p_dbm=-10.0))
    c.add(Inductor("L1", "IN", "OUT", 4e-9))
    c.add(Capacitor("C1", "OUT", "GND", 2e-12))
    c.add(RFLoad("L", inp="OUT"))
    return c


def test_several_carriers_are_solved_one_by_one():
    tones = [1e9, 2e9, 3.5e9]
    multi = lc_filter(tones).run(1e-7, rf_points=11).rf
    assert multi.carriers == tones
    for f in tones:
        one = lc_filter(f).run(1e-7, rf_points=11).rf
        assert np.allclose(multi.phasor("OUT", f), one.phasor("OUT"), rtol=1e-12, atol=0)
        s21 = one.snapshot(0.0, [f]).s[0, 1, 0]
        assert multi.gain_db("OUT", "SRC", f=f).at(5e-8) == pytest.approx(
            20 * np.log10(abs(s21)), abs=1e-9)
    with pytest.raises(ValueError, match="pass f="):
        multi.dbm("OUT")
    with pytest.raises(KeyError, match="no carrier"):
        multi.dbm("OUT", f=1.5e9)
    t = np.linspace(0, 1e-9, 7)
    want = sum(lc_filter(f).run(1e-7, rf_points=11).rf.demodulate("OUT", t) for f in tones)
    assert np.allclose(multi.demodulate("OUT", t), want, atol=1e-15)


def test_rf_errors():

    class Logic(Block):
        y = Digital(out=True)

    c = spdt()
    c.add(Logic("U9", y="O1"))
    with pytest.raises(ValueError, match="RF net cannot carry logic"):
        c.run(1e-7)


def test_front_end_example_runs():
    import importlib.util
    from pathlib import Path

    p = Path(__file__).resolve().parent.parent / "examples" / "rf_front_end_envelope.py"
    spec = importlib.util.spec_from_file_location("fe_example", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    res = mod.main()
    g = res.rf.gain_db("RX", "ANT")
    assert g.at(0.5e-6) < -50 and g.at(5.5e-6) > 14


def test_switch_states_are_passive():
    for n in (1, 2, 4, 8):
        for iso in (15.0, 30.0):
            for absorptive in (True, False):
                for on in range(n + 1):
                    s = throw_matrix(n, on, 0.5, iso, 20.0, absorptive)
                    assert np.linalg.svd(s, compute_uv=False)[0] <= 1 + 1e-12
                    if on:
                        assert abs(s[on, 0]) == pytest.approx(10 ** (-0.5 / 20))


def test_saved_run_carries_envelope_and_snapshots(tmp_path):
    from quirket.results import load, save
    from quirket.viewer.data import ViewerData
    from quirket.viewer.export import export_html, static_payload

    res = spdt().run(2e-6, rf_points=51)
    p = save(res, tmp_path / "spdt.qres", {"view": {"nets": ["SEL", "rf:O2"]}})
    back = load(p)
    assert np.allclose(back.rf.dbm("O1").y, res.rf.dbm("O1").y)
    assert back.rf.ports == ["SRC", "L1", "L2"]
    assert np.allclose(back.rf.snapshot(1.5e-6).interp([2e9]).s[0],
                       res.rf.snapshot(1.5e-6, [2e9]).s[0], atol=1e-12)
    data = ViewerData(back)
    info = data.info()
    rf_nets = [n["name"] for n in info["nets"] if n["kind"] == "rf"]
    assert {"rf:IN", "rf:O1", "rf:O2"} <= set(rf_nets)
    assert info["rf"]["fc"] == 2e9
    w = data.wave("rf:O2", 0.0, 2e-6)
    assert w["kind"] == "analog" and max(w["y"]) == pytest.approx(-0.5, abs=1e-6)
    snap = data.snap(1.5e-6)
    k = int(np.argmin(np.abs(np.asarray(snap["f"]) - 2e9)))
    assert snap["db"][2][0][k] == pytest.approx(-0.5, abs=1e-3)
    assert "rf" in static_payload(data)
    html = export_html(data, tmp_path / "v.html").read_text()
    assert "rfsnap" in html and "__QUIRKET_STATIC" in html


def test_viewer_rows_for_several_carriers(tmp_path):
    from quirket.results import load, save
    from quirket.viewer.data import ViewerData

    tones = [1e9, 3e9]
    res = lc_filter(tones).run(1e-7, rf_points=11)
    back = load(save(res, tmp_path / "lc.qres", rf_freqs=np.linspace(0.5e9, 4e9, 51)))
    assert back.rf.carriers == tones
    data = ViewerData(back)
    names = {n["name"] for n in data.info()["nets"] if n["kind"] == "rf"}
    assert {"rf:OUT@1GHz", "rf:OUT@3GHz", "rf:IN@1GHz"} <= names
    v = data.values(5e-8)
    for f in tones:
        want = res.rf.dbm("OUT", f=f).at(5e-8)
        assert v["v"][f"rf:OUT@{f / 1e9:.6g}GHz"] == pytest.approx(want, abs=1e-3)
    assert v["rf"]["OUT"] == pytest.approx(max(res.rf.dbm("OUT", f=f).at(5e-8) for f in tones),
                                           abs=1e-3)
    assert data.snap(5e-8)["carriers"] == tones


def test_saved_snapshots_stay_inside_sparameter_data(tmp_path):
    """The default snapshot grid (0.25 to 1.75 x carrier) is clipped to where an S-parameter
    file has data, so saving a run with a narrow filter file does not fail."""
    from quirket.results import load, save
    from quirket.rf import SParams

    f = np.linspace(1.5e9, 2.6e9, 23)
    s = np.zeros((f.size, 2, 2), complex)
    s[:, 1, 0] = s[:, 0, 1] = 0.9
    c = spdt()
    c.blocks.pop("L1")
    c.add(SParams("FL", Network(f, s, 50.0, name="filt"), port1="O1", port2="O1F"))
    c.add(RFLoad("L1", inp="O1F"))
    r = c.run(2e-6, rf_points=51)
    assert r.rf.data_range() == (1.5e9, 2.6e9)
    back = load(save(r, tmp_path / "f.qres"))
    assert back.rf.f[0] == pytest.approx(1.5e9) and back.rf.f[-1] == pytest.approx(2.6e9)
