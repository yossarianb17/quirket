"""Systems of boards (M7 stage A): boards are blocks that contain blocks, joined port to port.

A system is a ``quirket.toml`` with ``[[board]]`` and ``[[link]]`` tables instead of a single
``[board]``. Each board is built on its own, its block and net names are prefixed with
``<board>/``, and links join the nets of two connectors pin by pin (directly, or through a
cable or an S-parameter block). Ground nets (``GND``, ``0``) are shared by every board.
Decision: vault/Milestones/M7-app/Decisions/App - system.md. Example::

    [system]
    name = "revc_with_far_ends"

    [[board]]                       # a Quirket project (KiCad board plus its quirket.toml)
    name = "shield"
    project = "../../boards/rs422_uart_revC"
    fixtures = ["arduino_mega"]     # keep only these fixture types (links replace the rest)

    [[board]]                       # a Python board: function(circuit, **params) -> ports,
                                    # as module:function or file.py:function (beside this file)
    name = "far1"
    block = "quirket.boards.rs422_far:far_end"
    params = { channel = 1 }

    [[board]]                       # a bare KiCad board, or a Touchstone file
    name = "lna"
    touchstone = "lna.s2p"          # ports P1..Pn, one pin "1" each

    [[link]]
    from = "shield.J1"
    to = "far1.J1"
    pins = { "1" = "1" }            # optional; default pairs pins with the same number
    via = { block = "TwistedPair", pairs = [["1", "2"], ["3", "4"]], length = 10.0 }

    [run]
    stop = "auto"                   # the longest of the boards' own stop times, or seconds

A board's ports: a project or KiCad board's connectors (parts the mapping rules call
connectors), what a Python board returns, or a Touchstone file's ports. The built circuit
carries ``hierarchy`` (boards, their blocks and ports, links), which
:func:`quirket.results.save` stores with the run.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from quirket.core.circuit import Circuit
from quirket.core.elements import GROUND
from quirket.trust import load_module_attr

SEP = "/"


def _via_class(name: str, root):
    if ":" in name:
        return load_module_attr(name, root)
    from quirket import blocks, bridges, rf

    for mod in (bridges, blocks, rf):
        if hasattr(mod, name):
            return getattr(mod, name)
    raise ValueError(f"via block {name!r} not found (give 'module:Class')")


class _Union:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def join(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if rb in GROUND and ra not in GROUND:  # ground names win, then the 'from' side
            ra, rb = rb, ra
        self.p[rb] = ra


class System:
    def __init__(self, path: Path, config: dict):
        self.path = Path(path)
        self.config = config
        self.rows: list = []
        self.boards: dict[str, dict] = {}
        self.bench_name: str | None = None
        self.copper: str = "project"  # board copper for each board project (Project.set_copper)
        self.projects: dict = {}  # board name -> its Project, after a build
        self._find = None
        self.bench = None
        self.setup = None  # as Project.setup

    @property
    def root(self) -> Path:
        return self.path.parent

    @property
    def name(self) -> str:
        return self.config.get("system", {}).get("name", self.root.name)

    def file(self, key: str):
        """The PCB of the first board that has one (what the single-board viewer shows)."""
        for b in self.boards.values():
            if b.get(key):
                return Path(b[key])
        return None

    # boards ------------------------------------------------------------------------------------
    def board_project(self, spec: dict):
        """The Project behind a project or KiCad board, with this system's changes applied
        (fixture types kept, parts given blocks in the app)."""
        from quirket import project as qp

        if "project" in spec:
            pr = qp.load(self.root / spec["project"])
            if "blocks" in spec:  # parts given blocks in the app, for this board only
                pr.config = dict(pr.config)
                pr.config["blocks"] = {**pr.config.get("blocks", {}),
                                       **{k: _rel(v, self.root, pr.root) for k, v in spec["blocks"].items()}}
            if self.copper != "project" and (self.copper == "off" or pr.file("pcb") is not None):
                pr.set_copper(self.copper)  # a board without a PCB file has no copper to add
            if "fixtures" in spec:  # the board's own and its bench's
                pr.fixture_types = set(spec["fixtures"])
            if "bench" in spec:
                pr.bench_name = spec["bench"]
            return pr
        cfg = {"board": {k: spec[k] for k in ("kicad", "netlist", "pcb") if k in spec}}
        for k in ("supply", "params", "fixture", "stimulus", "blocks"):
            if k in spec:
                cfg[k] = spec[k]
        return qp.Project(self.root / f"{spec['name']}.board", cfg)

    def _build_board(self, spec: dict):

        name = spec["name"]
        if SEP in name or "." in name:
            raise ValueError(f"board name {name!r}: no '{SEP}' or '.'")
        info = {"name": name, "params": spec.get("params", {})}
        if "project" in spec or "kicad" in spec or "netlist" in spec:
            pr = self.board_project(spec)
            info["kind"] = "project" if "project" in spec else "kicad"
            info["source"] = str(pr.path) if "project" in spec else str(self.root / spec.get("kicad", spec.get("netlist")))
            c = pr.build()
            ports = {}
            for row in pr.rows:
                if row.rule == "connector":
                    comp = pr.netlist.components[row.ref]
                    from quirket.io.kicad import net_name

                    ports[row.ref] = {pin: pr.pin_node(row.ref, pin, net_name(n))
                                      for pin, n in comp.pins.items() if n}
            info["pcb"] = str(pr.file("pcb") or "")
            info["copper"] = pr.copper_nodes()
            info["pins"] = pr.pin_names()
            self.projects[name] = pr
            info["stop"] = pr.stop_auto
            self.rows += [(name, r) for r in pr.rows]
            return c, ports, info
        if "block" in spec:
            c = Circuit(name)
            from quirket.project import load_block_class  # file.py:function or module:function

            ports = load_block_class(self.root, spec["block"])(c, **spec.get("params", {}))
            info["kind"], info["source"] = "python", spec["block"]
            return c, ports, info
        if "touchstone" in spec:
            from quirket.rf import SParams

            f = self.root / spec["touchstone"]
            c = Circuit(name)
            blk = SParams("S", f, **{f"port{k}": f"P{k}" for k in range(1, _n_ports(f) + 1)})
            c.add(blk)
            ports = {f"P{k}": {"1": f"P{k}"} for k in range(1, blk.network.n_ports + 1)}
            info["kind"], info["source"] = "touchstone", str(f)
            return c, ports, info
        raise ValueError(f"board {name!r}: give project, kicad, netlist, block or touchstone")

    def build(self) -> Circuit:
        specs = self.config.get("board", [])
        if not specs:
            raise ValueError(f"{self.path}: no [[board]] tables")
        sysc = Circuit(self.name)
        hier = {"boards": {}, "links": []}
        self.rows, self.boards = [], {}
        port_nets: dict[str, dict[str, dict[str, str]]] = {}

        def pre(board, net):
            return net if net in GROUND else f"{board}{SEP}{net}"

        for spec in specs:
            c, ports, info = self._build_board(spec)
            name = info["name"]
            if name in self.boards:
                raise ValueError(f"duplicate board name {name!r}")
            names = []
            for blk in list(c.blocks.values()):
                blk._nets = {p: pre(name, n) for p, n in blk._nets.items()}
                blk.name = f"{name}{SEP}{blk.name}"
                blk._node_prefix = f"{name}{SEP}"  # nodes it names itself (board copper)
                blk._bound = {}
                sysc.add(blk)
                names.append(blk.name)
            port_nets[name] = {p: {pin: pre(name, n) for pin, n in pins.items()}
                               for p, pins in ports.items()}
            for k in ("data",):
                if hasattr(c, k):
                    setattr(sysc, f"{name}_{k}", getattr(c, k))
            info.update(blocks=names, ports=port_nets[name])
            self.boards[name] = info
            hier["boards"][name] = info

        self.projects = {k: v for k, v in self.projects.items() if k in self.boards}
        uf = _Union()
        self._find = uf.find
        sysc.node_alias = uf.find  # nodes blocks name themselves follow the links' joins
        for i, ln in enumerate(self.config.get("link", [])):
            hier["links"].append(self._link(i, ln, port_nets, uf, sysc))
        for blk in sysc.blocks.values():
            blk._nets = {p: uf.find(n) for p, n in blk._nets.items()}
        for b in hier["boards"].values():
            b["ports"] = {p: {pin: uf.find(n) for pin, n in pins.items()} for p, pins in b["ports"].items()}
        # board/NODE -> the system's node where links joined it to another (viewers map each
        # board's copper and nets onto the run's nodes with it)
        hier["alias"] = {x: uf.find(x) for x in list(uf.p) if uf.find(x) != x}

        rcfg = self.config.get("run", {})
        stop = rcfg.get("stop", "auto")
        stops = [b["stop"] for b in self.boards.values() if b.get("stop")]
        self.stop = (max(stops) if stops else None) if stop == "auto" else float(stop)
        from quirket.bench import apply_drives, pick

        self.bench = bench = pick(self.config, self.bench_name)
        if bench is not None:
            if bench.params or bench.fixture or bench.stimulus or bench.supply:
                raise ValueError(f"bench {bench.name!r}: a system bench drives nets "
                                 "(board/NET) only; put params, fixtures, stimulus and supply "
                                 "settings in a board's own bench")
            if stop == "auto" and bench.stop:
                self.stop = bench.stop
            elif stop == "auto":
                self.stop = max(self.stop or 0.0, bench.last_event() + 20e-6)
            copper = {f"{b}{SEP}{n}": uf.find(f"{b}{SEP}{h}") for b, i in self.boards.items()
                      for n, h in (i.get("copper") or {}).items()}
            pins = {f"{b}{SEP}{k}": uf.find(f"{b}{SEP}{v}") for b, i in self.boards.items()
                    for k, v in (i.get("pins") or {}).items()}
            apply_drives(sysc, bench, self.stop, copper, pins=pins)
        sysc.hierarchy = hier
        from quirket.rf import outside as rf_outside

        rf_outside.apply(sysc, (self.config.get("rf") or {}).get("outside",
                                                                rf_outside.PROJECT_DEFAULT))
        return sysc

    def _link(self, i, ln, port_nets, uf, sysc) -> dict:
        def side(ref):
            board, _, port = ref.partition(".")
            if board not in port_nets:
                raise ValueError(f"link {ref!r}: no board {board!r}")
            if port not in port_nets[board]:
                raise ValueError(f"link {ref!r}: board {board!r} has no port {port!r}; "
                                 f"ports: {sorted(port_nets[board])}")
            return port_nets[board][port]

        a, b = side(ln["from"]), side(ln["to"])
        pins = {str(k): str(v) for k, v in ln.get("pins", {}).items()}
        if not pins:
            pins = {p: p for p in a if p in b}
        bad = [p for p in pins if p not in a] + [q for q in pins.values() if q not in b]
        if bad:
            raise ValueError(f"link {ln['from']} -> {ln['to']}: unknown pins {bad}")
        rec = {"from": ln["from"], "to": ln["to"], "pins": pins,
               "unmatched": {"from": sorted(set(a) - set(pins)), "to": sorted(set(b) - set(pins.values()))},
               "via": None, "blocks": []}
        via = dict(ln.get("via", {}))
        tag = f"link{i + 1}"
        direct = dict(pins)
        if "block" in via:
            cls = _via_class(via.pop("block"), self.root)
            pairs = via.pop("pairs", None)
            if not pairs:
                raise ValueError(f"{tag}: a via block needs pairs = [[p, n], ...]")
            rec["via"] = {"block": cls.__name__, "pairs": pairs, **via}
            for k, (p, n) in enumerate(pairs):
                p, n = str(p), str(n)
                blk = cls(f"{tag}{SEP}W{k + 1}", a1=a[p], b1=a[n], a2=b[pins[p]], b2=b[pins[n]], **via)
                sysc.add(blk)
                rec["blocks"].append(blk.name)
                direct.pop(p), direct.pop(n)
        elif "touchstone" in via:
            from quirket.rf import SParams

            f = self.root / via["touchstone"]
            rec["via"] = {"touchstone": str(f)}
            for k, (p, q) in enumerate(list(direct.items())):
                blk = SParams(f"{tag}{SEP}S{k + 1}", f, port1=a[p], port2=b[q])
                sysc.add(blk)
                rec["blocks"].append(blk.name)
            direct = {}
        for p, q in direct.items():
            uf.join(a[p], b[q])
        return rec

    def set_copper(self, choice: str):
        """Board copper for every board of the system that is a project (see
        :meth:`quirket.project.Project.set_copper`); boards without a PCB file keep none."""
        choice = str(choice or "project").strip()
        if choice not in ("project", "off", "traces", "traces+power"):
            raise ValueError(f"layout: {choice!r}; choose project, off, traces or traces+power")
        self.copper = choice

    def port_node(self, net: str) -> str:
        """``board/NET``: the node its board gives the port (the connector pin where the net's
        copper is modelled), in the system's names."""
        board, sep, local = net.partition(SEP)
        if not sep or self._find is None:
            return net
        pr = self.projects.get(board)
        if pr is None:
            return self._find(net)
        return self._find(f"{board}{SEP}{pr.port_node(local)}")  # links may have renamed it

    def copper_nets(self) -> set[str]:
        return {f"{b}{SEP}{n}" for b, pr in self.projects.items() for n in pr.copper_nets()}

    def run(self, save_to=None, **kw):
        circuit = self.build()
        if self.setup is not None:
            self.setup(circuit)
        if self.stop is None:
            raise ValueError("no stop time: set [run] stop = <seconds>")
        rcfg = self.config.get("run", {})
        record = rcfg.get("record", "all")
        result = circuit.run(self.stop, record=record, **{**solver_options(rcfg), **kw})
        if save_to is not None:
            from quirket.results import save

            save(result, save_to, {"project": str(self.path), "system": True,
                                   "pcb": str(self.file("pcb") or "")})
        return circuit, result


SOLVER_KEYS = ("method", "reltol", "abstol_v", "abstol_i", "max_step", "first_step",
               "settle_logic", "digital_lookahead", "line_fmax")


def solver_options(rcfg: dict) -> dict:
    """Solver settings a ``[run]`` table may give (``reltol = 1e-5`` ...); the rest default."""
    return {k: rcfg[k] for k in SOLVER_KEYS if k in rcfg}


def _rel(entry, sys_root: Path, proj_root: Path):
    """A [blocks] entry written relative to the system file, made relative to the project."""
    from quirket.paths import relative

    def fix(spec):
        where, _, cls = spec.rpartition(":")
        if where.endswith(".py"):
            where = relative(sys_root / where, proj_root)
        return f"{where}:{cls}"

    if isinstance(entry, str):
        return entry if entry == "skip" else fix(entry)
    out = dict(entry)
    if "block" in out:
        out["block"] = fix(out["block"])
    if "touchstone" in out:
        out["touchstone"] = relative(sys_root / out["touchstone"], proj_root)
    return out


def _n_ports(f: Path) -> int:
    from quirket.rf import touchstone

    return touchstone.read(f).n_ports


def is_system(config: dict) -> bool:
    return isinstance(config.get("board"), list)


def load(path) -> System:
    p = Path(path)
    if p.is_dir():
        p = p / "quirket.toml"
    with open(p, "rb") as f:
        return System(p.resolve(), tomllib.load(f))
