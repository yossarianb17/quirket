"""The transient viewer driven in a real browser (Playwright, Chromium): clicks on the
waveforms place the cursors, and clicks on each board pane of a system run act on that pane.

Skipped when Playwright or its browser is missing, unless QUIRKET_BROWSER_TESTS=1 (CI), where
a missing browser fails the test instead."""

import json
import os
from pathlib import Path

import pytest

MINI = Path(__file__).parent / "fixtures" / "kicad_mini"


@pytest.fixture(scope="module")
def page():
    required = os.environ.get("QUIRKET_BROWSER_TESTS") == "1"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        if required:
            raise
        pytest.skip("playwright is not installed")
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:  # no browser on this machine
            if required:
                raise
            pytest.skip(f"no browser: {e}")
        pg = browser.new_page(viewport={"width": 1400, "height": 900})
        yield pg
        browser.close()


@pytest.fixture(scope="module")
def system_run(tmp_path_factory):
    """Two mini boards linked J1 to J1, run for 5 ns, with each board's copper saved."""
    from quirket.app.runs import layout_json
    from quirket.project import load

    tmp = tmp_path_factory.mktemp("sys")
    proj = tmp / "mini"
    proj.mkdir()
    (proj / "quirket.toml").write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[[supply]]
name = "V5"
net = "+5V"
volts = 5.0
[layout]
nets = ["SIG"]
""")
    (tmp / "quirket.toml").write_text(
        '[system]\nname = "two"\n\n[[board]]\nname = "a"\nproject = "mini"\n\n'
        '[[board]]\nname = "b"\nproject = "mini"\n\n[[link]]\nfrom = "a.J1"\nto = "b.J1"\n\n'
        '[run]\nstop = 5e-9\n')
    s = load(tmp / "quirket.toml")
    out = tmp / "runs" / "r1"
    out.mkdir(parents=True)
    s.run(save_to=out / "result.qres")
    (out / "layout.json").write_text(json.dumps(layout_json(s)))
    return out / "result.qres"


def test_clicks_on_the_waveforms_place_the_cursors(page, system_run):
    from quirket import trust
    from quirket.viewer.server import serve
    from quirket.viewer.session import open_result

    srv, url = serve(open_result(system_run), port=0, open_browser=False, block=False, path=str(system_run))
    try:
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + f"?key={trust.key()}&nets=a/SIG,b/SIG")
        for _ in range(100):  # not wait_for_function: the page's policy refuses eval
            if page.evaluate("typeof S !== 'undefined' && S.rows && S.rows.length > 0"):
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(300)
        box = page.locator("#wavecanvas").bounding_box()
        t0, t1 = page.evaluate("[S.t0, S.t1]")

        # a click at about 70 % of the plot puts cursor A there
        page.mouse.click(box["x"] + box["width"] * 0.7, box["y"] + 30)
        a = page.evaluate("S.cursorA")
        assert a is not None and t0 + 0.4 * (t1 - t0) < a < t1, (a, t0, t1)
        # shift-click places cursor B, and A stays
        page.keyboard.down("Shift")
        page.mouse.click(box["x"] + box["width"] * 0.45, box["y"] + 30)
        page.keyboard.up("Shift")
        b = page.evaluate("S.cursorB")
        assert b is not None and b < a and page.evaluate("S.cursorA") == a
        # a drag ends cleanly: the next click still moves A
        page.mouse.move(box["x"] + box["width"] * 0.6, box["y"] + 30)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.65, box["y"] + 30, steps=4)
        page.mouse.up()
        page.mouse.click(box["x"] + box["width"] * 0.9, box["y"] + 30)
        assert page.evaluate("S.cursorA") > a

        # each board pane takes clicks (the pane's own board)
        panes = page.locator(".bcanvas")
        assert panes.count() == 2
        for k in range(2):
            pb = panes.nth(k).bounding_box()
            page.mouse.click(pb["x"] + pb["width"] / 2, pb["y"] + pb["height"] / 2)
        assert errors == []
    finally:
        srv.shutdown()


MINE = '''from pathlib import Path

Path(__file__).with_name("RAN").write_text("x")


def fx(c, **kw):
    pass
'''
MINE_TOML = '''[system]
name = "s"

[[board]]
name = "a"
netlist = "a.net"

[[board.fixture]]
type = "mine.py:fx"
'''
MINE_NET = '''(export (version "E") (components (comp (ref "R1") (value "1k")))
(nets (net (code "1") (name "/A") (node (ref "R1") (pin "1")))))'''


def test_the_app_asks_once_before_a_projects_python_runs(page, tmp_path):
    from quirket import trust
    from quirket.app.api import AppState
    from quirket.viewer.server import serve

    d = tmp_path / "proj"
    d.mkdir()
    (d / "mine.py").write_text(MINE)
    (d / "quirket.toml").write_text(MINE_TOML)
    (d / "a.net").write_text(MINE_NET)
    srv, url = serve(None, open_browser=False, block=False, app=AppState(str(d)), page="lab.html")
    try:
        errors = []
        page.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
        page.goto(url + f"?key={trust.key()}")
        page.locator("#trno").click()
        assert not (d / "RAN").exists()
        page.reload()
        page.locator("#tryes").click()
        page.wait_for_timeout(1500)
        assert trust.trusted(d / "mine.py") and (d / "RAN").exists()
        page.reload()
        page.wait_for_timeout(1000)
        assert page.locator("#tryes").count() == 0
        assert errors == []
    finally:
        srv.shutdown()


RC_NET = '''(export (version "E") (components (comp (ref "R1") (value "1k")) (comp (ref "C1") (value "1n")))
(nets (net (code "1") (name "/IN") (node (ref "R1") (pin "1")))
(net (code "2") (name "/OUT") (node (ref "R1") (pin "2")) (node (ref "C1") (pin "1")))
(net (code "3") (name "GND") (node (ref "C1") (pin "2")))))'''
RC_TOML = '''[board]
name = "rc"
netlist = "a.net"

[bench.step]
stop = 10e-6

[bench.step.drive]
IN = { pwl = [[0, 0], [1e-6, 0], [1.001e-6, 3.3]] }

[run]
bench = "step"
'''


def test_a_test_is_written_run_and_kept_in_the_app(page, tmp_path):
    from quirket import trust
    from quirket.app.api import AppState
    from quirket.viewer.server import serve

    (tmp_path / "quirket.toml").write_text(RC_TOML)
    (tmp_path / "a.net").write_text(RC_NET)
    srv, url = serve(None, open_browser=False, block=False, app=AppState(str(tmp_path)), page="lab.html")
    f = tmp_path / "tests" / "signal_test.py"
    try:
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + f"?key={trust.key()}")
        page.locator('[data-s="Tests"]').click()
        # Quirket's own tests: one small menu, each a form of its own
        assert page.locator("#bt-quick option").count() == 8 and page.locator(".cards .card").count() == 0
        page.locator("#bt-quick").select_option("transient")
        assert page.locator('[data-run="transient"]').count() == 1

        page.locator("#ts-new").click()
        page.locator('[data-ts-start="signal"]').click()
        page.locator(".tsed .cm-content").wait_for()
        page.locator('[data-ts-v="net"]').fill("OUT")  # the form follows the code
        assert page.locator("#bt-tl polyline").count() == 1  # the bench's stimulus, above the code
        assert not f.exists()
        page.locator("#ts-run").click()
        page.locator("#tryes").click()  # writing and running Python needs the folder's trust
        page.locator('#insp [data-chart]').wait_for(timeout=60_000)  # results beside the code
        assert f.exists() and "def signal_test(t, net)" in f.read_text()
        assert page.locator(".tsed").count() == 1 and "At the end" in page.locator("#insp").inner_text()

        page.locator(".tsed .cm-content").click()
        page.keyboard.press("Control+End")
        page.keyboard.type("def x(t:")
        page.locator("#ts-goerr").wait_for()  # a mistake is said as it is typed
        for _ in range(8):
            page.keyboard.press("Backspace")
        page.keyboard.type("    t.check(0)")
        page.locator("#ts-run").click()
        page.locator("#ts-goline").wait_for(timeout=60_000)
        page.locator("#ts-goline").click()
        assert "t.check(0)" in page.locator(".tsed .cm-line").all()[-1].inner_text()

        page.locator("#ts-tobench").click()
        page.locator("#bt-save").click()
        page.locator("#bt-save[disabled]").wait_for()
        assert page.locator('[data-bt-code="tests/signal_test.py"]').count() == 1
        toml = (tmp_path / "quirket.toml").read_text()
        assert "tests/signal_test.py:signal_test" in toml and 'net = "OUT"' in toml
        assert errors == []
    finally:
        srv.shutdown()


BUS_TOML = RC_TOML.replace('[run]\nbench = "step"\n', '''[bench.bus]
stop = 2e-3

[bench.bus.drive]
"C1.1" = { i2c = "38: 01 00; wait 1e-3; 50: 00 / 2", sda = "R1.1", rate = 100e3, delay = 50e-6 }
OUT = { r = 50 }

[run]
bench = "bus"
''')


def test_an_i2c_drive_on_a_pin_name_is_shown_and_kept_by_the_form(page, tmp_path):
    """The Test benches Form shows an I2C drive as I2C (not as DC), takes REF.PIN names as the
    drive's net and its SDA, draws its transfers on the timeline, keeps a drive it has no
    fields for whole, and saves an edit without losing either."""
    import tomllib

    from quirket import trust
    from quirket.app.api import AppState
    from quirket.viewer.server import serve

    (tmp_path / "quirket.toml").write_text(BUS_TOML)
    (tmp_path / "a.net").write_text(RC_NET)
    srv, url = serve(None, open_browser=False, block=False, app=AppState(str(tmp_path)), page="lab.html")
    try:
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url + f"?key={trust.key()}")
        page.locator('[data-s="Tests"]').click()
        page.locator('[data-bt-pick="bus"]').click()
        page.locator('[data-bt-f="0.i2c"]').wait_for()
        assert page.locator('[data-bt-kind="0"]').input_value() == "i2c"
        assert page.locator('[data-bt-f="0.sda"]').input_value() == "R1.1"
        assert page.locator('[data-bt-kind="1"]').input_value() == "other"
        assert "r = 50" in page.locator('[data-bt-other="1"]').inner_text()
        page.locator('#bt-tl rect[data-bus="50 W 00 R 2"]').wait_for()
        checks = page.locator("#bt-checks").inner_text()
        assert "not a net" not in checks, checks

        page.locator('[data-bt-f="0.delay"]').fill("20u")
        page.locator("#bt-save").click()
        page.locator("#bt-save[disabled]").wait_for()
        drive = tomllib.loads((tmp_path / "quirket.toml").read_text())["bench"]["bus"]["drive"]
        assert drive["C1.1"] == {"i2c": "38: 01 00; wait 1e-3; 50: 00 / 2", "sda": "R1.1",
                                 "rate": 100e3, "delay": 20e-6}
        assert drive["OUT"] == {"r": 50}

        page.locator('[data-bt-f="0.sda"]').fill("NOPE")
        page.locator("#bt-checks", has_text="NOPE is not a net").wait_for()
        assert errors == []
    finally:
        srv.shutdown()


def test_a_run_opens_with_its_rf_path_and_moving_signals_shown(page, tmp_path):
    from quirket import Circuit, trust
    from quirket.bench import Bench, apply_drives
    from quirket.blocks import Resistor
    from quirket.results import save
    from quirket.viewer.server import serve
    from quirket.viewer.session import open_result

    c = Circuit("t")
    c.add(Resistor("R1", a="A", b="B", r=50.0))
    apply_drives(c, Bench.from_config("x", {"drive": {"A": {"rf": 1e9, "dbm": -30}, "B": {"load": 50}}}), 1e-6)
    f = tmp_path / "r.qres"
    save(c.run(1e-6), f)
    srv, url = serve(open_result(f), port=0, open_browser=False, block=False, path=str(f))
    try:
        page.goto(url + f"?key={trust.key()}")
        for _ in range(100):
            if page.evaluate("typeof S !== 'undefined' && S.rows && S.rows.length > 1"):
                break
            page.wait_for_timeout(100)
        assert page.evaluate("S.rows.map(r => r.net)") == ["rf:A", "rf:B"]
    finally:
        srv.shutdown()


def test_rf_view_shows_the_control_signals_too(page, tmp_path):
    """Colouring a board by RF power keeps the other signals on the plot visible on it, brighter
    the higher they are; a digital net that changes opens on the plot like an analog one."""
    from quirket import trust
    from quirket.project import load
    from quirket.viewer.server import serve
    from quirket.viewer.session import open_result

    f = tmp_path / "quirket.toml"
    f.write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "{(MINI / 'mini.kicad_pcb').as_posix()}"
[run]
stop = 1e-6
bench = "b"
[bench.b.drive]
SIG = {{ pwl = [[0, 0], [0.5e-6, 0], [0.501e-6, 3.3]] }}
""")
    load(f).run(save_to=tmp_path / "result.qres")
    srv, url = serve(open_result(tmp_path / "result.qres"), port=0, open_browser=False, block=False,
                     path=str(tmp_path / "result.qres"))
    try:
        page.goto(url + f"?key={trust.key()}")
        for _ in range(100):
            if page.evaluate("typeof S !== 'undefined' && !!S.board && S.rows && S.rows.length > 0"):
                break
            page.wait_for_timeout(100)
        assert page.evaluate("S.rows.some(r => r.net === 'SIG')")
        at = "(async t => {{ S.cursorA = t; setBoardMode('rf'); await loadValues(); const k = Object.keys(S.board.board_to_sim).find(n => S.board.board_to_sim[n] === 'SIG'); return netStyle(k); }})({})"
        low, high = page.evaluate(at.format("0.2e-6")), page.evaluate(at.format("0.9e-6"))
        own = page.evaluate("S.rows.find(r => r.net === 'SIG').color")
        assert low["lit"] and high["lit"] and low["color"] == high["color"] == own
        assert high["alpha"] > 0.9 and 0.2 < low["alpha"] < 0.5
        page.evaluate("S.info.nets.push({name: 'D', kind: 'digital'}); S.rows.push({net: 'D', kind: 'digital'})")
        assert [page.evaluate(f"rowLevel(S.rows[S.rows.length - 1], {v})") for v in (0, 1, "'Z'")] == [0, 1, 0.5]
    finally:
        srv.shutdown()


def test_a_run_whose_pcb_is_gone_says_so_and_still_opens_on_its_signals(page, tmp_path):
    from quirket import trust
    from quirket.project import load
    from quirket.viewer.server import serve
    from quirket.viewer.session import open_result

    (tmp_path / "quirket.toml").write_text(f"""
[board]
netlist = "{(MINI / 'mini.net').as_posix()}"
pcb = "gone.kicad_pcb"
[run]
stop = 1e-6
bench = "b"
[bench.b.drive]
SIG = {{ pwl = [[0, 0], [0.5e-6, 0], [0.501e-6, 3.3]] }}
""")
    q = tmp_path / "result.qres"
    load(tmp_path / "quirket.toml").run(save_to=q)
    srv, url = serve(open_result(q), port=0, open_browser=False, block=False, path=str(q))
    try:
        page.goto(url + f"?key={trust.key()}")
        for _ in range(100):
            if page.evaluate("typeof S !== 'undefined' && S.rows && S.rows.length > 0"):
                break
            page.wait_for_timeout(100)
        assert page.evaluate("S.rows.some(r => r.net === 'SIG')")
        assert "gone.kicad_pcb" in page.locator("#nopcb").inner_text()
    finally:
        srv.shutdown()
