"""A bench, a test or the command line sets a ``[[supply]]``'s voltage (issue #59): a fixed
corner, a ramp, a sweep; the supply keeps its name, so its current is still reported. A drive
on a supply net is a clear error, not a singular matrix.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Parts - supply behaviour.md."""

import json

import pytest

from quirket import testing
from quirket.project import load

NET = """(export (version "E")
  (components
    (comp (ref "J1") (value "PWR")) (comp (ref "R1") (value "1k")) (comp (ref "R2") (value "1k")))
  (nets
    (net (code "1") (name "VIN") (node (ref "J1") (pin "1")) (node (ref "R1") (pin "1")))
    (net (code "2") (name "MID") (node (ref "R1") (pin "2")) (node (ref "R2") (pin "1")))
    (net (code "3") (name "GND") (node (ref "J1") (pin "2")) (node (ref "R2") (pin "2")))))
"""

TOML = """
[board]
name = "divider"
netlist = "b.net"
[[supply]]
name = "VS"
net = "VIN"
volts = 5.0
[blocks]
J1 = "skip"
[run]
stop = 1e-6
[bench.nominal]
[bench.vin_min.supply.VS]
volts = 4.5
[bench.vin_max.supply.VIN]
volts = 16.0
[bench.ramp.supply.VS]
pwl = [[0, 0], [1e-6, 12.0]]
"""

TEST = """
def v(t):
    b = t.run()
    t.number("V(MID)", b.v("MID").y[-1], "V")
    t.number("I(VS)", -b.i("VS").y[-1], "A")

def corners(t):
    for volts in (4.5, 16.0):
        b = t.run(supply={"VS": volts})
        t.number(f"V(MID) at {volts:g}", b.v("MID").y[-1], "V")
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "b.net").write_text(NET)
    (tmp_path / "quirket.toml").write_text(TOML)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "t.py").write_text(TEST)
    return tmp_path


def _run(root, test="tests/t.py:v", **params):
    out = root / "o" / str(len(list((root / "o").glob("*"))) if (root / "o").exists() else 0)
    out.mkdir(parents=True)
    s = testing.run(root / "quirket.toml", out, test, params)["summary"]
    return {i["name"]: i["value"] for i in s["results"]}


@pytest.mark.parametrize(("bench", "vin"), [("nominal", 5.0), ("vin_min", 4.5),
                                            ("vin_max", 16.0), ("ramp", 12.0)])
def test_bench_sets_the_supply(project, bench, vin):
    """By the supply's name or its net, held or ramped; its current is still reported."""
    got = _run(project, bench=bench)
    assert got["V(MID)"] == pytest.approx(vin / 2, rel=1e-6)
    assert got["I(VS)"] == pytest.approx(vin / 2e3, rel=1e-6)


def test_a_run_setting_overrides_the_bench(project):
    """``supply.NAME`` from --set or --sweep, over the bench's own setting."""
    got = _run(project, bench="vin_min", **{"supply.VS": "9"})
    assert got["V(MID)"] == pytest.approx(4.5, rel=1e-6)


def test_a_test_corners_the_supply(project):
    got = _run(project, "tests/t.py:corners")
    assert got["V(MID) at 4.5"] == pytest.approx(2.25, rel=1e-6)
    assert got["V(MID) at 16"] == pytest.approx(8.0, rel=1e-6)


def test_the_command_line_sweeps_a_supply(project, tmp_path):
    from quirket.cli import main

    out = tmp_path / "sweep"
    assert main(["test", str(project / "quirket.toml"), "v", "--sweep", "supply.VS=4.5,16",
                 "-o", str(out)]) == 0
    for vin in ("4.5", "16"):
        res = json.loads(next((out / f"supply.VS={vin}").glob("manifest.json")).read_text())
        mid = next(i for i in res["summary"]["results"] if i["name"] == "V(MID)")
        assert mid["value"] == pytest.approx(float(vin) / 2, rel=1e-6)


def test_a_drive_on_a_supply_net_is_a_clear_error(project):
    (project / "quirket.toml").write_text(TOML + "[bench.bad.drive]\nVIN = 4.5\n")
    pr = load(project / "quirket.toml")
    pr.bench_name = "bad"
    with pytest.raises(ValueError, match=r"held by the voltage source VS.*bench\.bad\.supply\.VS"):
        pr.build()


def test_a_setting_for_no_supply_is_an_error(project):
    (project / "quirket.toml").write_text(TOML + "[bench.typo.supply.V5]\nvolts = 3.0\n")
    pr = load(project / "quirket.toml")
    pr.bench_name = "typo"
    with pytest.raises(ValueError, match=r"no \[\[supply\]\] V5; supplies: VS \(VIN\)"):
        pr.build()


@pytest.mark.parametrize("spec", ["{ amps = 1 }", "{ volts = 1, pwl = [[0, 1]] }", "true"])
def test_bad_supply_settings_fail_on_load(project, spec):
    (project / "quirket.toml").write_text(TOML + f"[bench.bad.supply]\nVS = {spec}\n")
    with pytest.raises(ValueError, match="supply VS"):
        from quirket.bench import benches

        benches(load(project / "quirket.toml").config)


def test_the_app_keeps_a_bench_s_supply_settings():
    """The Test benches page writes the bench back with its supply table."""
    import tomllib

    from quirket.app.workspace import render_bench

    b = {"supply": {"VS": {"volts": 4.5}, "+5V": {"pwl": [[0, 0], [1e-6, 5.0]]}}}
    assert tomllib.loads(render_bench("vin_min", b))["bench"]["vin_min"] == b
