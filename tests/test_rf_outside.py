"""S-parameter data asked for outside its frequency range (trial gap: a filter file shorter than
the sweep stopped the whole run). A network holds its edge values there under the "hold"
policy (a project's default), the analysis flags each result entry that depends on held data,
and "error" keeps the old stop, per project or per part. KiCad and Python boards get the same
policy. References: the networks' own data (exact), a 6 dB pad's S21 held flat (1e-9 dB)."""

import json

import numpy as np
import pytest

from quirket.core.circuit import Circuit
from quirket.rf import Network
from quirket.rf.outside import UNKNOWN_TOL_DB, held

ATT = 10 ** (-6 / 20)


def pad(f_hi_ghz: float) -> Network:
    """A matched 6 dB pad with data from 0.1 GHz to ``f_hi_ghz``."""
    f = np.linspace(0.1e9, f_hi_ghz * 1e9, 50)
    s = np.zeros((f.size, 2, 2), complex)
    s[:, 0, 1] = s[:, 1, 0] = ATT
    return Network(f, s, 50.0, "pad")


def s2p(path, f_hi_ghz: float):
    f = np.linspace(0.1, f_hi_ghz, 50)
    path.write_text("# GHz S RI R 50\n" + "".join(
        f"{x:.6f} 0 0 {ATT} 0 {ATT} 0 0 0\n" for x in f))


def test_interp_holds_edge_values_and_records_the_span():
    net = pad(3.0)
    with pytest.raises(ValueError, match='outside = "hold"'):
        net.interp([2e9, 4e9])
    assert net.held_span is None
    out = net.interp([2e9, 4e9, 5e9], outside="hold")
    assert np.allclose(out.s[1:], net.s[-1])  # the 3 GHz point, held
    assert net.held_span == (4e9, 5e9)
    net.outside = "hold"
    net.interp([0.05e9])
    assert net.held_span == (0.05e9, 5e9)
    with pytest.raises(ValueError, match="give one of"):
        net.interp([9e9], outside="extrapolate")


# A board: RF_IN -> FL1 -> RF_OUT, and FL2 hanging off RF_OUT behind 10 kohm into 50 ohm (so it
# barely touches the path). Both filters are 6 dB pads; FL2's data stops at 3 GHz.
NET = """(export (version "E")
  (components
    (comp (ref "FL1") (value "PAD")) (comp (ref "FL2") (value "PAD"))
    (comp (ref "R1") (value "10k")) (comp (ref "R2") (value "50")))
  (nets
    (net (code "1") (name "/RF_IN") (node (ref "FL1") (pin "1")))
    (net (code "2") (name "/RF_OUT") (node (ref "FL1") (pin "2")) (node (ref "R1") (pin "1")))
    (net (code "3") (name "/STUB") (node (ref "R1") (pin "2")) (node (ref "FL2") (pin "1")))
    (net (code "4") (name "/END") (node (ref "FL2") (pin "2")) (node (ref "R2") (pin "1")))
    (net (code "5") (name "GND") (node (ref "R2") (pin "2")))))
"""

TEST = """
def gain(t, f_stop: float = 5e9):
    b = t.run()
    f = [1e9, 2e9, 4e9, f_stop]
    for x, g in zip(f, b.gain_db("RF_IN", "RF_OUT", f)):
        t.number(f"S21 at {x:g} Hz", g, "dB")
"""


def board(d, fl1_ghz=10.0, fl2_ghz=3.0, rf="", fl1=""):
    d.mkdir(exist_ok=True)
    (d / "b.net").write_text(NET)
    s2p(d / "fl1.s2p", fl1_ghz)
    s2p(d / "fl2.s2p", fl2_ghz)
    (d / "quirket.toml").write_text(
        f'[board]\nname = "b"\nnetlist = "b.net"\n{rf}\n[blocks]\n'
        f'FL1 = {{ touchstone = "fl1.s2p"{fl1} }}\nFL2 = {{ touchstone = "fl2.s2p" }}\n'
        '[run]\nstop = 1e-7\n')
    (d / "tests").mkdir(exist_ok=True)
    (d / "tests" / "t.py").write_text(TEST)
    return d / "quirket.toml"


def run_test(toml, out):
    from quirket import testing

    out.mkdir()
    return testing.run(toml, out, "tests/t.py:gain", {})["summary"]


def test_a_short_file_off_the_path_no_longer_stops_the_run(tmp_path):
    s = run_test(board(tmp_path / "b"), tmp_path / "o")
    got = [i["value"] for i in s["results"]]
    # 4 and 5 GHz included; the 10 kohm stub costs 0.02 dB at every frequency
    assert all(abs(v - got[0]) < 1e-9 for v in got) and abs(got[0] + 6.0) < 0.03
    out = s["data_outside"]
    assert out["held"]["FL2"]["data"] == [1e8, 3e9] and out["held"]["FL2"]["used"] == [4e9, 5e9]
    # FL2 moves S21 by far less than UNKNOWN_TOL_DB (the tiny S11 and S22 it does move)
    assert "S21 (RF_IN to RF_OUT)" not in out["flagged"]
    assert any("FL2" in w and "held" in w for w in s["data_warnings"])


def test_a_short_file_on_the_path_is_held_and_its_points_flagged(tmp_path):
    s = run_test(board(tmp_path / "b", fl1_ghz=3.0, fl2_ghz=10.0), tmp_path / "o")
    got = [i["value"] for i in s["results"]]
    assert all(abs(v - got[0]) < 1e-9 for v in got)  # the 3 GHz edge value, held
    flagged = s["data_outside"]["flagged"]
    assert flagged["S21 (RF_IN to RF_OUT)"] == [4e9, 5e9]  # 1 and 2 GHz are inside the data
    assert any(f"more than {UNKNOWN_TOL_DB:g} dB" in w for w in s["data_warnings"])


def test_error_policy_per_project_and_per_part(tmp_path):
    with pytest.raises(ValueError, match="frequencies outside"):
        run_test(board(tmp_path / "a", fl1_ghz=3.0, rf='[rf]\noutside = "error"\n'), tmp_path / "oa")
    with pytest.raises(ValueError, match="frequencies outside"):
        run_test(board(tmp_path / "b", fl1_ghz=3.0, fl1=', outside = "error"'), tmp_path / "ob")
    # the part's own "hold" wins over the project's "error"
    s = run_test(board(tmp_path / "c", fl1_ghz=3.0, fl2_ghz=10.0, rf='[rf]\noutside = "error"\n',
                       fl1=', outside = "hold"'), tmp_path / "oc")
    assert "FL1" in s["data_outside"]["held"]
    with pytest.raises(ValueError, match="give one of"):
        run_test(board(tmp_path / "d", rf='[rf]\noutside = "clip"\n'), tmp_path / "od")


def test_cli_prints_the_warnings(tmp_path, capsys):
    from quirket.cli import main

    toml = board(tmp_path / "b", fl1_ghz=3.0)
    main(["test", str(toml), "gain", "-o", str(tmp_path / "o")])
    text = capsys.readouterr().out
    assert "warning: FL1: S-parameters asked for from 4 GHz to 5 GHz" in text
    assert "warning: S21 (RF_IN to RF_OUT) depends on held S-parameter data" in text
    man = json.loads((tmp_path / "o" / "manifest.json").read_text())
    assert man["summary"]["data_warnings"]


def test_cli_run_warns_about_held_data(tmp_path, capsys):
    """A run whose carrier lies past a part's data (an RF drive at 4 GHz on a 3 GHz file)
    completes and says what it held."""
    from quirket.cli import main

    toml = board(tmp_path / "b", fl1_ghz=3.0)
    toml.write_text(toml.read_text() + 'bench = "tone"\n[bench.tone]\n[bench.tone.drive]\n'
                    'RF_IN = { rf = 4e9, dbm = -10 }\n')
    main(["run", str(toml), "-o", str(tmp_path / "r.qres")])
    out = capsys.readouterr().out
    assert "warning: FL1: S-parameters asked for at 4 GHz" in out


BOARD_PY = '''
from quirket.rf import Network, SParams
import numpy as np


def build(c, f_hi=3e9):
    f = np.linspace(0.1e9, f_hi, 50)
    s = np.zeros((f.size, 2, 2), complex)
    s[:, 0, 1] = s[:, 1, 0] = 10 ** (-6 / 20)
    c.add(SParams("FL1", Network(f, s), port1="A", port2="B"))
    return {"J1": {"1": "A"}, "J2": {"1": "B"}}
'''


def test_a_python_board_gets_the_same_policy(tmp_path, monkeypatch):
    """A system of boards applies [rf] outside to every board, whatever made it."""
    from quirket.system import load

    (tmp_path / "outside_board.py").write_text(BOARD_PY)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "quirket.toml").write_text(
        '[[board]]\nname = "py"\nblock = "outside_board:build"\n')
    c = load(tmp_path).build()
    net = c.sparams([1e9, 4e9], ["py/A", "py/B"], unknown_tol_db=UNKNOWN_TOL_DB)
    assert np.allclose(np.abs(net.s[:, 1, 0]), ATT)
    assert net.unknown[1, 1, 0] and not net.unknown[0, 1, 0]
    assert held(c)[0]["used"] == [4e9, 4e9]
    (tmp_path / "quirket.toml").write_text(
        '[rf]\noutside = "error"\n[[board]]\nname = "py"\nblock = "outside_board:build"\n')
    with pytest.raises(ValueError, match="frequencies outside"):
        load(tmp_path).build().sparams([4e9], ["py/A", "py/B"])


def test_python_api_default_is_unchanged():
    """Outside a project the default stays "error" (a script asks for "hold" itself)."""
    from quirket.rf import SParams

    c = Circuit("x")
    c.add(SParams("F", pad(3.0), port1="A", port2="B"))
    with pytest.raises(ValueError, match="frequencies outside"):
        c.sparams([4e9], ["A", "B"])
