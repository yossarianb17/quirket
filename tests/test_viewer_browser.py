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
