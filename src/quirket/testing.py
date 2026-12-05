"""Tests a project defines itself.

A test is a Python function in the project's ``tests/`` folder whose first argument is ``t``::

    # tests/power.py
    def rail_comes_up(t, net="VCC", volts=3.0):
        \"\"\"Does the rail reach its voltage?\"\"\"
        board = t.run()                       # the board, under the test's bench
        v = board.v(net)
        t.number("Final voltage", v.y[-1], "V")
        t.curve("Rail", {net: v}, x="time (s)", y="V")
        t.check("Reaches its voltage", v.y[-1] >= volts)

The other arguments are the test's settings: the app makes the form from their names and
defaults. Quirket knows nothing about what a test measures. A test reports numbers, checks,
tables, curves and notes, and one display shows them all.

Listing a project's tests reads the files without running them.
"""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path

import numpy as np

from quirket.rf.outside import Notes

FOLDER = "tests"
_UNSET = object()
MAX_POINTS = 2000  # of one curve in a result: what a screen can show


# finding ------------------------------------------------------------------------------------
def _default(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError):
        raise ValueError("a default must be a plain value (number, text, True or False)") from None


def _choices(node):
    """The choices of ``Literal["a", "b"]``."""
    if isinstance(node, ast.Subscript) and getattr(node.value, "id", getattr(node.value, "attr", "")) == "Literal":
        items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        return [str(_default(x)) for x in items]
    return None


def _kind(a) -> str:
    """What a setting with no default holds: text, unless its annotation says a number."""
    k = getattr(a.annotation, "id", "")
    return k if k in ("float", "int", "bool") else "str"


def _text(v) -> str:
    if isinstance(v, float) and float(f"{v:g}") == v:
        return f"{v:g}".replace("e+0", "e").replace("e-0", "e-").replace("e+", "e")  # 2.4e9, not 2400000000.0
    return str(v).lower() if isinstance(v, bool) else str(v)


def _form(fn: ast.FunctionDef) -> dict:
    if fn.args.vararg or fn.args.kwarg or fn.args.posonlyargs:
        raise ValueError("give each setting its own named argument (no *args, **kwargs or /)")
    args, given = fn.args.args, fn.args.defaults
    pairs = list(zip(args, [None] * (len(args) - len(given)) + list(given), strict=True))[1:]
    pairs += list(zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True))
    form = {}
    for a, d in pairs:
        if a.arg in ("bench", "layout", "type", "name"):
            raise ValueError(f"{a.arg!r} is a setting every test has: use another name")
        value = None if d is None else _default(d)
        if d is not None and not isinstance(value, (bool, int, float, str)):
            raise ValueError(f"{a.arg}: a default must be a number, text, True or False")
        p = {"label": a.arg.replace("_", " "), "default": "" if d is None else _text(value),
             "kind": _kind(a) if d is None else type(value).__name__, "required": d is None}
        ch = ["true", "false"] if p["kind"] == "bool" else _choices(a.annotation)
        if ch:
            p["choices"] = {c: c for c in ch}
        form[a.arg] = p
    return form


def read(rel: str, code: str | None, root=None) -> dict[str, dict]:
    """The tests in one file's text (``code``, or the file itself when None). Nothing is run."""
    from quirket.app.runs import BENCH_PARAM, COPPER_PARAM

    out = {}
    try:
        tree = ast.parse((Path(root) / rel).read_text(encoding="utf-8") if code is None else code)
    except (SyntaxError, ValueError, OSError, RecursionError, MemoryError) as e:
        line = e.lineno if isinstance(e, SyntaxError) else None
        where = f"line {line}: {e.msg}" if isinstance(e, SyntaxError) else str(e)
        return {rel: {"title": rel, "doc": "", "params": {}, "user": True, "file": rel, "line": line,
                      "error": f"{rel}, {where}"}}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name.startswith("_"):
            continue
        if not fn.args.args or fn.args.args[0].arg != "t":
            continue
        d = {"title": fn.name.replace("_", " "), "doc": ast.get_docstring(fn) or "", "user": True,
             "file": rel, "line": fn.lineno, "params": {"bench": BENCH_PARAM, "layout": COPPER_PARAM}}
        try:
            d["params"] = {**d["params"], **_form(fn)}
        except ValueError as e:
            d["error"] = f"{rel}, {fn.name}: {e}"
        out[f"{rel}:{fn.name}"] = d
    return out


def find(root) -> dict[str, dict]:
    """The project's tests: ``{"tests/file.py:function": {title, doc, params, user, file, line}}``.
    Files are read, not run. A file or test that cannot be used carries ``error``."""
    out = {}
    base = Path(root) / FOLDER
    for f in sorted(base.glob("*.py")) if base.is_dir() else []:
        out.update(read(f"{FOLDER}/{f.name}", None, root))
    return out


def test_file(root, rel: str) -> Path:
    """``tests/NAME.py`` of a project as a path; anything else is refused."""
    base = (Path(root) / FOLDER).resolve()
    f = (Path(root) / rel).resolve()
    if not re.fullmatch(FOLDER + r"/[A-Za-z]\w*\.py", rel, re.ASCII) or f.parent != base or Path(root).resolve() not in f.parents:
        raise ValueError(f"{rel}: a test file is {FOLDER}/NAME.py, NAME being letters, digits and _")
    return f


test_file.__test__ = False  # not a pytest function


def values(test: dict, params: dict) -> dict:
    """A form's text as the function's arguments, each of its default's type."""
    out = {}
    for k, p in test["params"].items():
        if k in ("bench", "layout"):
            continue
        v = params.get(k, "")
        if v in ("", None):
            if p["required"]:
                raise ValueError(f"{p['label']}: needs a value")
            continue
        if p.get("choices") and _text(v) not in p["choices"]:
            raise ValueError(f"{p['label']}: choose one of {', '.join(p['choices'])}")
        kind = p["kind"]
        try:
            if kind == "bool":
                v = _text(v) == "true"
            elif kind == "int":
                x = float(v)
                if x != int(x):
                    raise ValueError
                v = int(x)
            elif kind == "float":
                v = float(v)
            else:
                v = str(v)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{p['label']}: expected {'a whole number' if kind == 'int' else 'a number'}, "
                             f"got {v!r}") from None
        out[k] = v
    return out


# running ------------------------------------------------------------------------------------
class Board:
    """The board after a run under a bench: its signals, and its RF behaviour in the state it
    had at a time of the run."""

    def __init__(self, project, circuit, result, notes=None):
        self.project = project
        self.circuit = circuit
        self.result = result
        self.bench = getattr(project, "bench", None)
        # S-parameter data used outside its range: the test's notes, gathered over its runs
        self.notes = Notes() if notes is None else notes
        # whether the run had an RF side, read now: a frequency-domain analysis of the circuit
        # sets it up again without one (Circuit._setup), and the next call must still know
        self._rf_side = bool(getattr(circuit, "_rf_elements", None))
        self._note_held()

    def _note_held(self) -> None:
        self.notes.add_held(self.circuit)

    def node(self, net: str) -> str:
        """The circuit's name for a net of the board (``board/NET`` in a system)."""
        return self.project.port_node(net)

    def v(self, net: str):
        """A net's voltage over time (a Waveform: ``.t``, ``.y``, ``.at(time)``, ``.crossings(level)``)."""
        if net not in self.result._col:
            net = self.node(net)
        return self.result.v(net)

    def d(self, net: str):
        """A digital net's level over time."""
        return self.result.d(net)

    def i(self, source: str):
        """Current through a source over time."""
        return self.result.i(source)

    def block(self, name: str):
        """A block of the circuit (a UART receiver's bytes, say)."""
        return self.circuit.blocks[name]

    @property
    def rf(self):
        """The RF nets over time (an Envelope: ``.dbm(net)``, ``.phasor(net)``), when a source
        drives them. Nets may be named by a part's pin (``J2.1``) here too."""
        rf = self.result.rf
        return None if rf is None else _PinNames(rf, self.project)

    def carrier(self, net: str, k: int = 1):
        """Peak amplitude of harmonic ``k`` of the carrier on a net over time (a Waveform),
        from a bench run as a circuit envelope (``[bench.NAME.envelope]``)."""
        from quirket.core.waveform import Waveform

        env = getattr(self.result, "carrier", None)
        if env is None:
            raise ValueError("carrier(): the bench is not run as an envelope "
                             "([bench.NAME.envelope] f0 = ...)")
        node = net if net in env.hb.engine.index else self.node(net)
        return Waveform(env.times, env.amplitude(node, k), f"{net} h{k}")

    def settled(self) -> float:
        """The bench's settle time, or the end of the run when that is earlier."""
        return min(self.bench.settle, self.result.stop) if self.bench is not None else self.result.stop

    def sparams(self, freqs, ports, at=None, z0=50.0):
        """S-parameters between nets, with every switch and amplifier in the state it has at
        time ``at`` (default: :meth:`settled`). A Network: ``.f``, ``.s[k, i, j]``.

        A part whose S-parameter data stops short of ``freqs`` holds its edge values there
        when its policy is "hold" (``[rf] outside``, the project default): ``.unknown`` then
        marks the entries that depend on it, and the test's warnings say so."""
        from quirket.rf import outside

        freqs = np.atleast_1d(np.asarray(freqs, dtype=float))
        # parts whose data a sweep leaves, held at their edge values: flag what depends on them
        tol = outside.UNKNOWN_TOL_DB if outside.holds_within(self.circuit, freqs) else None
        net = self._sparams(freqs, ports, at, z0, tol)
        self._note_held()
        name = getattr(self.bench, "name", "") if self.bench is not None else ""
        self.notes.add_flags(net, ports, f" under bench {name}" if name else "")
        return net

    def _sparams(self, freqs, ports, at, z0, tol):
        from quirket.rf.envelope import Probe, _stateful

        at = self.settled() if at is None else float(at)
        if not 0 <= at <= self.result.stop:
            raise ValueError(f"at = {at:g} s is outside the run (0 to {self.result.stop:g} s)")
        if getattr(self.circuit, "engine", None) is not None and not self._rf_side:
            # no RF side: linearise the run itself at ``at`` (switches, drivers, transistors)
            return self.circuit.sparams(freqs, [self.node(p) for p in ports], z0=z0, at=at,
                                        result=self.result, unknown_tol_db=tol)
        blocks = _stateful(self.circuit)
        probe = Probe(self.result, at)
        kept = {b.name: b.__dict__.get("rf_initial", _UNSET) for b in blocks}
        states = {b.name: b.rf_update(at, probe) for b in blocks}
        try:
            for b in blocks:
                b.rf_initial = states[b.name]
            return self.circuit.sparams(freqs, [self.node(p) for p in ports], z0=z0,
                                        unknown_tol_db=tol)
        finally:
            for b in blocks:
                if kept[b.name] is _UNSET:
                    b.__dict__.pop("rf_initial", None)
                else:
                    b.rf_initial = kept[b.name]

    def dc(self, net: str, at=None) -> float:
        """A net's settled DC voltage with every switch, driver and source in its state at
        time ``at`` (default: :meth:`settled`): capacitors open, so a rail still charging or
        discharging in the run reads its final value. Needs a run with no RF side."""
        from quirket.rf.analysis import _engine_at

        at = self.settled() if at is None else float(at)
        key = round(at, 15)
        cache = self.__dict__.setdefault("_dc", {})
        if key not in cache:
            cache[key] = _engine_at(self.circuit, at, self.result)
        _engine, index, x = cache[key]
        node = net if net in index else self.node(net)
        return 0.0 if node in ("GND", "0") else float(x[index[node]])

    def gain_db(self, a: str, b: str, freqs, at=None):
        """Gain from net ``a`` to net ``b`` in dB: one number for one frequency, else an array."""
        s = self.sparams(freqs, [a, b], at).s[:, 1, 0]
        g = 20.0 * np.log10(np.maximum(np.abs(s), 1e-30))
        return float(g[0]) if np.ndim(freqs) == 0 else g

    def path(self, a: str, b: str, carrier: float, bandwidth: float, at=None, points: int = 201):
        """The path from ``a`` to ``b`` as a channel a modulated signal can go through
        (:mod:`quirket.comms`), over ``bandwidth`` around ``carrier``."""
        from quirket.comms.channel import network_channel

        f = np.linspace(carrier - bandwidth / 2, carrier + bandwidth / 2, int(points))
        return network_channel(self.sparams(f, [a, b], at), carrier)


class _PinNames:
    """An object whose methods take net names, also taking ``REF.PIN`` for a net."""

    def __init__(self, inner, project):
        self._inner, self._project = inner, project

    def _name(self, x):
        pin = self._project.pin_net(x) if isinstance(x, str) and hasattr(self._project, "pin_net") else None
        return self._project.port_node(x) if pin is not None else x

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def call(*args, **kw):
            return attr(*(self._name(a) for a in args), **{k: self._name(v) for k, v in kw.items()})

        return call


def _value(v):
    """A number, true/false or text as JSON can hold it (None: not a number, or infinite)."""
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)) or (isinstance(v, np.ndarray) and v.size == 1):
        x = float(np.ravel(v)[0])
        return x if math.isfinite(x) else None
    return str(v)


class Test:
    """What a test function gets as ``t``: run the board, report what was found."""

    __test__ = False  # not a pytest class

    def __init__(self, project_path, out, bench="", layout="project", supply=None):
        self.project_path = Path(project_path)
        self.root = self.project_path.parent
        self.out = Path(out)
        self.bench = bench or ""
        self.layout = layout or "project"
        self.supply = dict(supply or {})  # {supply name or net: volts}: over the bench's
        self.items: list[dict] = []
        self.files: list[str] = []
        self.warnings: list[str] = []
        self.data_notes = Notes()  # S-parameter data used outside its range, over all runs

    # running
    def benches(self) -> list[str]:
        """The names of the project's test benches."""
        from quirket import project as qp
        from quirket.bench import benches

        return list(benches(qp.load(self.project_path).config))

    def run(self, bench=None, stop=None, setup=None, layout=None, supply=None) -> Board:
        """Run the board in time and give it back. ``bench``: another bench than the test's;
        ``setup(circuit, node)``: adds blocks before the run (an RF source, a load), ``node(net)``
        being the circuit's name for a net; ``supply``: ``{supply name or net: volts}`` (or
        ``{"pwl": [[t, V], ...]}``) over the bench's and the run's ``supply.NAME`` settings, so
        a test can corner or sweep a ``[[supply]]``. The first run is saved, so the viewer can
        open it."""
        from quirket import project as qp
        from quirket.app.runs import copper_warnings, layout_json

        pr = qp.load(self.project_path)
        pr.bench_name = (self.bench if bench is None else bench) or None
        pr.supply_settings = {**self.supply, **(supply or {})}
        if stop is not None:
            pr.config = {**pr.config, "run": {**pr.config.get("run", {}), "stop": float(stop)}}
        pr.set_copper(layout or self.layout)
        if setup is not None:
            pr.setup = lambda c: setup(c, pr.port_node)
        if "result.qres" in self.files:
            circuit, r = pr.run()
        else:
            circuit, r = pr.run(save_to=self.out / "result.qres")
            self.files.append("result.qres")
            lay = layout_json(pr)
            if lay is not None:
                (self.out / "layout.json").write_text(json.dumps(lay))
                self.files.append("layout.json")
        self.warnings += [w for w in copper_warnings(pr) if w not in self.warnings]
        return Board(pr, circuit, r, self.data_notes)

    # reporting
    def number(self, name: str, value, unit: str = "") -> None:
        self.items.append({"kind": "number", "name": str(name), "value": _value(value), "unit": str(unit)})

    def check(self, name: str, ok, detail: str = "") -> bool:
        """A pass or a fail. The test passes when every check does."""
        ok = bool(ok)
        self.items.append({"kind": "check", "name": str(name), "ok": ok, "detail": str(detail)})
        return ok

    def table(self, name: str, columns, rows) -> None:
        columns = [str(c) for c in columns]
        rows = [[_value(x) for x in r] for r in rows]
        bad = next((r for r in rows if len(r) != len(columns)), None)
        if bad is not None:
            raise ValueError(f"table {name!r}: a row has {len(bad)} cells for {len(columns)} columns")
        self.items.append({"kind": "table", "name": str(name), "columns": columns, "rows": rows})

    def curve(self, name: str, series: dict, x: str = "", y: str = "", logx=False, logy=False) -> None:
        """Lines on one plot: ``{"label": (xs, ys)}``, or a Waveform for a label. Long ones are thinned for the screen."""
        out = {}
        for label, data in series.items():
            xs, ys = (data.t, data.y) if hasattr(data, "t") and hasattr(data, "y") else data
            xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
            if xs.shape != ys.shape or xs.ndim != 1:
                raise ValueError(f"curve {name!r}, {label!r}: give two lists of the same length")
            xs, ys = thin(xs, ys)
            out[str(label)] = [[_value(v) for v in xs], [_value(v) for v in ys]]
        self.items.append({"kind": "curve", "name": str(name), "series": out, "x": str(x), "y": str(y),
                           "logx": bool(logx), "logy": bool(logy)})

    def report(self, name: str, report, curves: bool = True) -> bool:
        """Show a check's report (phase noise, jitter, ACLR, spectral mask, PDN, timing, eye:
        anything with ``passed`` and ``summary()``): its figures as numbers, a check named
        ``name``, and its plots (``curves()``) unless ``curves`` is False. Returns the verdict."""
        summary = report.summary() if hasattr(report, "summary") else {}
        for key, v in summary.items():
            if isinstance(v, (bool, np.bool_)) or v is None:
                continue
            if isinstance(v, (int, float, np.integer, np.floating)):
                label, unit = _unit_of(key)
                self.number(f"{name}: {label}", v, unit)
        rows = getattr(report, "rows", None)
        if callable(rows):
            cols, data = rows()
            if data:
                self.table(f"{name}: details", cols, data)
        if curves and hasattr(report, "curves"):
            for title, c in report.curves().items():
                self.curve(f"{name}: {title}", c["series"], c.get("x", ""), c.get("y", ""),
                           c.get("logx", False), c.get("logy", False))
        detail = report.detail() if hasattr(report, "detail") else ""
        return self.check(name, report.passed, detail)

    def note(self, text: str) -> None:
        self.items.append({"kind": "note", "text": str(text)})

    def file(self, name: str) -> Path:
        """Where to write a file that belongs to this run (listed with its results)."""
        f = (self.out / name).resolve()
        if f.parent != self.out.resolve() or f.name in ("manifest.json", "run.log", "report.html", "result.qres"):
            raise ValueError(f"{name!r}: give a plain file name of your own")
        if f.name not in self.files:
            self.files.append(f.name)
        return f

    def summary(self) -> dict:
        checks = [i["ok"] for i in self.items if i["kind"] == "check"]
        return {"results": self.items, "bench": self.bench or None, "copper_warnings": self.warnings,
                **({"data_warnings": self.data_notes.messages(),
                    "data_outside": self.data_notes.to_dict()} if self.data_notes.parts else {}),
                **({"pass": all(checks)} if checks else {})}


_UNITS = (("_dbm", "dBm"), ("_dbc", "dBc"), ("_db", "dB"), ("_hz", "Hz"), ("_s", "s"),
          ("_ohm", "ohm"), ("_rad", "rad"), ("_deg", "deg"), ("_v", "V"))


def _unit_of(key: str) -> tuple[str, str]:
    """A summary key's label and unit (``jitter_s`` -> ("jitter", "s"))."""
    for suffix, unit in _UNITS:
        if key.endswith(suffix):
            return key[: -len(suffix)].replace("_", " "), unit
    return key.replace("_", " "), ""


def thin(x, y, n: int = MAX_POINTS):
    """At most about ``n`` points, keeping each stretch's lowest and highest, so a narrow spike
    stays in the picture."""
    if len(x) <= n:
        return x, y
    keep = {0, len(x) - 1}
    for part in np.array_split(np.arange(len(x)), n // 2):
        yy = y[part]
        if not np.all(np.isnan(yy)):
            keep.add(int(part[np.nanargmin(yy)]))
            keep.add(int(part[np.nanargmax(yy)]))
    k = np.array(sorted(keep))
    return x[k], y[k]


def supply_params(params: dict) -> dict:
    """A run's ``supply.NAME = volts`` settings (``--set``, ``--sweep``) as {NAME: volts}."""
    out = {}
    for k, v in params.items():
        if k.startswith("supply."):
            name = k[len("supply."):]
            try:
                out[name] = float(v)
            except (TypeError, ValueError):
                raise ValueError(f"{k}: expected volts, got {v!r}") from None
    return out


def run(project_path, out, test: str, params: dict) -> dict:
    """Run one of the project's tests (``tests/file.py:function``)."""
    from quirket.project import load_block_class

    root = Path(project_path).parent
    d = find(root).get(test)
    if d is None:
        raise ValueError(f"this project has no test {test!r}")
    if d.get("error"):
        raise ValueError(d["error"])
    kw = values(d, params)
    t = Test(project_path, out, str(params.get("bench") or "").strip(),
             str(params.get("layout") or "project"), supply_params(params))
    load_block_class(root, test)(t, **kw)
    if not t.items:
        t.note("The test reported nothing. Use t.number, t.check, t.table or t.curve to show what it found.")
    return {"files": t.files, "summary": t.summary()}
