"""Starting points for a new test, and what the test editor offers to insert.

A skeleton is the shape of a kind of test. It names no board, net, frequency or limit, and it
never passes or fails anything: those are the writer's to add, where the TODO lines say.
"""

from __future__ import annotations

SKELETONS = [
    {"key": "blank", "title": "Blank", "doc": "Run the bench, report what you like.", "code": '''
def NAME(t):
    """TODO: the question this test answers."""
    board = t.run()
    # TODO: read signals from board, then report with t.number, t.curve, t.table or t.check
'''},
    {"key": "signal", "title": "A signal over time", "doc": "Plot one net and measure it.", "code": '''
def NAME(t, net):
    """TODO: what should this signal do?"""
    board = t.run()
    v = board.v(net)
    t.curve("Signal", {net: v}, x="time (s)", y="V")
    t.number("At the end", v.y[-1], "V")
    # TODO: t.check("what must be true", condition)
'''},
    {"key": "timing", "title": "Timing between two signals", "doc": "When each signal crosses a level.", "code": '''
def NAME(t, first, second, level: float):
    """TODO: which edge should follow which, and how soon?"""
    board = t.run()
    a, b = board.v(first), board.v(second)
    t.curve("Signals", {first: a, second: b}, x="time (s)", y="V")
    t.table("Crossings", ["signal", "time (s)"],
            [[first, x] for x in a.crossings(level)] + [[second, x] for x in b.crossings(level)])
    # TODO: pick the edges that matter, report the delay, and t.check it
'''},
    {"key": "benches", "title": "Compare benches", "doc": "The same measurement under each test bench.", "code": '''
def NAME(t, net):
    """TODO: what should change from one bench to the next?"""
    rows = []
    for bench in t.benches():
        board = t.run(bench=bench)
        rows.append([bench, board.v(net).y[-1]])
    t.table("Under each bench", ["bench", "at the end (V)"], rows)
    # TODO: t.check("what must be true", condition)
'''},
    {"key": "path", "title": "A path over frequency", "doc": "Gain between two nets, in the state the bench sets.", "code": '''
import numpy as np


def NAME(t, source, output, start: float, stop: float):
    """TODO: what should get through, and what should not?"""
    board = t.run()
    f = np.linspace(start, stop, 201)
    gain = board.gain_db(source, output, f)
    t.curve("Gain", {"gain": (f, gain)}, x="frequency (Hz)", y="dB")
    # TODO: t.check("what must be true", condition)
'''},
    {"key": "link", "title": "A modulated signal through a path", "doc": "A signal you choose, through the board, into a receiver you describe.", "code": '''
import numpy as np

from quirket.comms import Modem
from quirket.comms.chain import ChainLink


def NAME(t, source, output, modulation, carrier: float, rate: float, power_dbm: float):
    """TODO: which signal must get through, and how well?"""
    board = t.run()
    path = board.path(source, output, carrier, 8 * rate)
    # TODO: add the rest of the link to the list (noise, amplifiers: see quirket.comms.chain)
    link = ChainLink(Modem(modulation), rate, [path])
    result = link.semi_analytic(power_dbm)
    t.number("Bit error rate", float(np.ravel(result.ber)[0]))
    # TODO: t.check("what must be true", condition)
'''},
    {"key": "added", "title": "Add a part and sweep it", "doc": "Attach something for the run (a load, a source) and vary it.", "code": '''
from quirket.blocks import Resistor


def NAME(t, net):
    """TODO: what should hold as the added part changes?"""
    rows = []
    for value in []:  # TODO: the values to try
        def setup(circuit, node, value=value):
            circuit.add(Resistor("ADDED", a=node(net), b="GND", r=value))  # TODO: the part to add

        board = t.run(setup=setup)
        rows.append([value, board.v(net).y[-1]])
    t.table("Sweep", ["value", "at the end (V)"], rows)
    # TODO: t.check("what must be true", condition)
'''},
]

TOOLS = [
    ("Run the board", [
        ("board = t.run()", "under this test's bench"),
        ('board = t.run(bench="NAME")', "under another bench"),
        ("board = t.run(stop=1e-3)", "for another length of time"),
        ("t.benches()", "the names of the project's benches")]),
    ("Read it", [
        ("v = board.v(net)", "a voltage over time: v.t, v.y, v.at(time)"),
        ("v.crossings(level)", "the times it crosses a level"),
        ("board.d(net)", "a digital level over time"),
        ("board.i(source)", "the current through a source"),
        ("board.gain_db(a, b, f)", "gain between two nets"),
        ("board.sparams(f, [a, b])", "S-parameters between nets"),
        ("board.path(a, b, carrier, bandwidth)", "a channel for a modulated signal"),
        ("board.block(name)", "a block of the circuit")]),
    ("Report", [
        ('t.number("name", value, "unit")', "one number"),
        ('t.curve("name", {"label": v}, x="time (s)", y="V")', "lines on a plot"),
        ('t.table("name", ["column"], [[value]])', "a table"),
        ('t.check("name", condition)', "a pass or a fail"),
        ('t.note("text")', "a remark"),
        ('t.file("name.csv")', "where to write a file of your own")]),
]


def all_() -> dict:
    return {"skeletons": [{k: s[k] for k in ("key", "title", "doc")} | {"code": s["code"].lstrip("\n")}
                          for s in SKELETONS],
            "tools": [{"title": t, "items": [{"code": c, "doc": d} for c, d in items]} for t, items in TOOLS]}
