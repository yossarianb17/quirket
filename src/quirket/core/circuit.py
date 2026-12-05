"""Circuits (netlists of blocks), the build-time ``Builder`` and SPICE export."""

from __future__ import annotations

import inspect
import re

import numpy as np

from quirket.core import elements as E
from quirket.core.block import Block, BoundPin, Diff
from quirket.core.digital import Kernel
from quirket.core.engine import Engine, Options, Watch
from quirket.core.waveform import Result


def _net(x) -> str:
    if isinstance(x, BoundPin):
        return x.net
    return str(x)


class DriverHandle:
    """Returned by ``Builder.driver``: ``.set(level, after=dt)`` ramps the output."""

    def __init__(self, stage: E.SwitchedStage, block: Block):
        self.stage, self.block = stage, block

    def set(self, level, after: float = 0.0):
        lv = 1.0 if level in (1, "H", True) else 0.0
        kernel = self.block._kernel
        t0 = (kernel.now if kernel else 0.0) + after
        self.stage.command(lv, t0)

    def to(self, fraction: float, after: float = 0.0):
        """Ramp the output to a fraction of the way from the low rail to the high rail (a DAC
        output: VOUT = lo + fraction (hi - lo) behind r_up = r_dn), ``after`` seconds from now."""
        kernel = self.block._kernel
        t0 = (kernel.now if kernel else 0.0) + after
        self.stage.command(min(1.0, max(0.0, float(fraction))), t0)

    def enable(self, on: bool, after: float = 0.0):
        """Turn the output on, or to high impedance (both legs off), ``after`` seconds from now."""
        kernel = self.block._kernel
        t0 = (kernel.now if kernel else 0.0) + after
        self.stage.enable(1.0 if on else 0.0, t0)


class Builder:
    """Ready-made pieces a block's ``build()`` uses. Names are prefixed with the block name."""

    def __init__(self, circuit: Circuit, block: Block):
        self.c, self.block = circuit, block
        self._k = 0
        # A block moved into a larger circuit under a prefix (a board in a system of boards)
        # names its own nodes in its board's namespace: those names get the prefix here, so a
        # block that builds on nodes it was handed (board copper, by pin node) stays joined to
        # the parts. Its pins' nets are already prefixed, and ground is shared.
        self._pre = getattr(block, "_node_prefix", "")
        self._own = set(block._nets.values()) if self._pre else set()

    def _name(self, kind):
        self._k += 1
        return f"{self.block.name}.{kind}{self._k}"

    def _n(self, x) -> str:
        net = _net(x)
        if not (not self._pre or isinstance(x, BoundPin) or net in E.GROUND or net in self._own
                or net.startswith(self._pre)):
            net = self._pre + net
        # nets a system's links joined go by one name; a node a block names itself follows it
        alias = getattr(self.c, "node_alias", None)
        return alias(net) if alias is not None and net not in E.GROUND else net

    def node(self, name: str) -> str:
        return f"{self.block.name}.{name}"

    def _add(self, el):
        el.block = self.block.name
        self.c._elements.append(el)
        return el

    def resistor(self, a, b, r, name=None):
        return self._add(E.Resistor(name or self._name("R"), self._n(a), self._n(b), r))

    def capacitor(self, a, b, c, name=None):
        return self._add(E.Capacitor(name or self._name("C"), self._n(a), self._n(b), c))

    def inductor(self, a, b, ind, name=None):
        return self._add(E.Inductor(name or self._name("L"), self._n(a), self._n(b), ind))

    def coupled_inductors(self, pairs, L, name=None):
        """Inductors ``pairs[i] = (a, b)`` with inductance matrix ``L`` (self and mutual, H)."""
        return self._add(E.CoupledInductors(name or self._name("K"),
                                            [(self._n(a), self._n(b)) for a, b in pairs], L))

    def series_rlc(self, a, b, r, ind, c, name=None):
        """R, L, C in series with no internal node (see :class:`quirket.core.elements.SeriesRLC`)."""
        return self._add(E.SeriesRLC(name or self._name("M"), self._n(a), self._n(b), r, ind, c))

    def ideal_transformer(self, pairs, turns, name=None):
        """Ideal transformer (see :class:`quirket.core.elements.IdealTransformer`): windings
        ``pairs[i] = (dot, end)`` of ``turns[i]``."""
        return self._add(E.IdealTransformer(name or self._name("X"),
                                            [(self._n(a), self._n(b)) for a, b in pairs],
                                            turns))

    def vsource(self, p, n, value, name=None):
        if isinstance(value, (list, tuple)):
            value = E.PWL(value)
        return self._add(E.VSource(name or self._name("V"), self._n(p), self._n(n), value))

    def isource(self, p, n, value, name=None):
        if isinstance(value, (list, tuple)):
            value = E.PWL(value)
        return self._add(E.ISource(name or self._name("I"), self._n(p), self._n(n), value))

    def regulator(self, vin, out, gnd, vnom, v_drop, r_out=0.0, i_q=0.0, name=None, en=None,
                  v_on=None, v_off=None, i_limit=None):
        """Linear regulator (see :class:`quirket.core.elements.Regulator`); ``en`` an enable
        input (on above ``v_on``, off below ``v_off``), ``i_limit`` a current limit."""
        return self._add(E.Regulator(name or self._name("U"), self._n(vin), self._n(out),
                                     self._n(gnd), vnom, v_drop, r_out, i_q,
                                     en=self._n(en) if en is not None else None, v_on=v_on,
                                     v_off=v_off, i_limit=i_limit))

    def iv_load(self, a, k, v, i, name=None):
        """A load drawing ``i(v)`` from ``a`` to ``k``: rows ``(v, i)``, linear between them and
        past both ends (:class:`~quirket.core.elements.IVLoad`)."""
        return self._add(E.IVLoad(name or self._name("B"), self._n(a), self._n(k),
                                  E.IVTable(v, i)))

    def diode(self, a, k, i_s=1e-14, n=1.0, cj=0.0, name=None):
        return self._add(E.Diode(name or self._name("D"), self._n(a), self._n(k), i_s, n, cj))

    def bjt(self, c, b, e, polarity=1, name=None, **params):
        """Bipolar transistor (see :class:`quirket.core.devices.BJT`); ``params`` are the
        SPICE model card's, lower or upper case. Internal nodes exist where RC, RB, RE > 0."""
        from quirket.core.devices import BJT

        name = name or self._name("Q")
        short = name.split(".")[-1]
        pl = {k.lower(): float(v) for k, v in params.items()}
        c, b, e = self._n(c), self._n(b), self._n(e)
        ci = self.node(short + "_c") if pl.get("rc", 0) > 0 else c
        bi = self.node(short + "_b") if pl.get("rb", 0) > 0 else b
        ei = self.node(short + "_e") if pl.get("re", 0) > 0 else e
        return self._add(BJT(name, c, b, e, ci, bi, ei, polarity, **pl))

    def mosfet(self, d, g, s, polarity=1, name=None, **params):
        """MOSFET, SPICE level 1 with W = L = 1 (see :class:`quirket.core.devices.MOSFET`)."""
        from quirket.core.devices import MOSFET

        name = name or self._name("M")
        short = name.split(".")[-1]
        pl = {k.lower(): float(v) for k, v in params.items()}
        d, g, s = self._n(d), self._n(g), self._n(s)
        di = self.node(short + "_d") if pl.get("rd", 0) > 0 else d
        gi = self.node(short + "_g") if pl.get("rg", 0) > 0 else g
        si = self.node(short + "_s") if pl.get("rs", 0) > 0 else s
        return self._add(MOSFET(name, d, g, s, di, gi, si, polarity, **pl))

    def jfet(self, d, g, s, polarity=1, name=None, **params):
        """JFET, SPICE level 1 (see :class:`quirket.core.devices.JFET`); ``params`` are the
        model card's. Internal nodes exist where RD, RS > 0."""
        from quirket.core.devices import JFET

        name = name or self._name("J")
        short = name.split(".")[-1]
        pl = {k.lower(): float(v) for k, v in params.items()}
        d, g, s = self._n(d), self._n(g), self._n(s)
        di = self.node(short + "_d") if pl.get("rd", 0) > 0 else d
        si = self.node(short + "_s") if pl.get("rs", 0) > 0 else s
        return self._add(JFET(name, d, g, s, di, si, polarity, **pl))

    def junction_diode(self, a, k, name=None, **params):
        """Diode from a SPICE model card (see :class:`quirket.core.devices.JunctionDiode`):
        IS, N, RS, CJO, VJ, M, FC, TT."""
        from quirket.core.devices import JunctionDiode

        name = name or self._name("D")
        short = name.split(".")[-1]
        pl = {k_.lower(): float(v) for k_, v in params.items()}
        a, k = self._n(a), self._n(k)
        ai = self.node(short + "_a") if pl.get("rs", 0) > 0 else a
        return self._add(JunctionDiode(name, a, k, ai, **pl))

    def tline(self, p1, n1, p2, n2, z0, td, name=None):
        return self._add(E.TLine(name or self._name("T"), self._n(p1), self._n(n1), self._n(p2), self._n(n2),
                                 z0, td))

    def divider(self, hi, lo, mid, ratio=0.5, r_total=10e3):
        self.resistor(hi, mid, r_total * (1 - ratio))
        self.resistor(mid, lo, r_total * ratio)

    def driver(self, out, rail_hi, rail_lo, r_up, r_dn=None, t_rise=5e-9, init=0,
               enable=None):
        """CMOS output: ``out`` pulled to ``rail_hi`` through r_up or ``rail_lo`` through r_dn.

        ``t_rise`` is the time for the control to go fully from one rail to the other.
        ``enable`` (True / False) gives the output a high-impedance state, switched with
        ``handle.enable(on, after=dt)``; the value is the state at power-up. None: always on.
        """
        st = E.SwitchedStage(self._name("X"), self._n(rail_hi), self._n(out), self._n(rail_lo),
                             r_up, r_dn if r_dn is not None else r_up, t_rise, s0=float(init))
        if enable is not None:
            st.enable_control(1.0 if enable else 0.0)
        self._add(st)
        return DriverHandle(st, self.block)

    def table_driver(self, out, rail_hi, rail_lo, pullup=None, pulldown=None,
                     power_clamp=None, gnd_clamp=None, t_rise=1e-9, t_fall=None, init=0,
                     enable=None):
        """Output from I-V tables (see :class:`quirket.core.elements.TableStage`, an IBIS
        buffer): each table an :class:`~quirket.core.elements.IVTable` or ``(v, i)`` lists, or
        None. ``t_rise`` / ``t_fall``: the switching control's ramp time each way. Returns a
        handle as :meth:`driver` does (``set``, ``enable``)."""
        def tab(x):
            return x if x is None or isinstance(x, E.IVTable) else E.IVTable(*x)

        st = E.TableStage(self._name("X"), self._n(rail_hi), self._n(out), self._n(rail_lo),
                          tab(pullup), tab(pulldown), tab(power_clamp), tab(gnd_clamp),
                          t_rise, s0=float(init))
        if t_fall is not None:
            st.t_fall = float(t_fall)
        if enable is not None:
            st.enable_control(1.0 if enable else 0.0)
        self._add(st)
        return DriverHandle(st, self.block)

    def switch(self, a, b, r_on, r_off=0.0, t_ramp=1e-9, init=0):
        """Analog switch a-b (see :class:`quirket.core.elements.Switch`): ``handle.set(1)``
        closes it, ``handle.set(0)`` opens it, ramping over ``t_ramp``. ``r_off`` 0: open is
        no conductance."""
        sw = E.Switch(self._name("S"), self._n(a), self._n(b), r_on, r_off, t_ramp,
                      s0=float(init))
        self._add(sw)
        return DriverHandle(sw, self.block)

    def amplifier(self, inp, inn, ref, out, gain, f_pole=0.0, r_out=0.0, hi=None, lo=None,
                  swing_hi=0.0, swing_lo=0.0, i_q=0.0, name=None):
        """Voltage amplifier (see :class:`quirket.core.elements.Amplifier`)."""
        name = name or self._name("A")
        x = self.node(name.split(".")[-1] + "_pole") if f_pole else None
        return self._add(E.Amplifier(name, self._n(inp), self._n(inn), self._n(ref),
                                     self._n(out), gain, f_pole, r_out,
                                     self._n(hi) if hi is not None else None,
                                     self._n(lo) if lo is not None else None,
                                     swing_hi, swing_lo, i_q, x=x))

    def watch(self, expr, high, low, on_change, init=None):
        """Analog-to-digital: call ``on_change(level, t)`` when v crosses high/low."""
        if isinstance(expr, Diff):
            p, n = expr.p.net, expr.n.net
        else:
            p, n = self._n(expr), "GND"
        self.c._watches.append((p, n, float(high), float(low), on_change, init, self.block.name))


def spice_namer():
    """A node-name function for SPICE text: characters SPICE rejects become ``_``, and since
    SPICE also ignores case, a name that would then clash with another net's (``IN-`` and
    ``IN+`` both ``IN_``) gets ``_2``, ``_3``... Its ``names`` dict maps each net to its SPICE
    name, for reading results back."""
    names: dict[str, str] = {}
    taken: set[str] = set()

    def nm(n):
        if n in E.GROUND:
            return "0"
        got = names.get(n)
        if got is None:
            base = got = re.sub(r"[^A-Za-z0-9_]", "_", n)
            k = 2
            while got.lower() in taken:
                got, k = f"{base}_{k}", k + 1
            names[n] = got
            taken.add(got.lower())
        return got

    nm.names = names
    return nm


RSHUNT = 1e9  # ohm: ties a net with no DC path to ground (as ngspice's rshunt option)


def floating_nets(elements) -> list[str]:
    """Nets with no DC path to ground (only capacitors, current sources or nothing join them
    to the rest), e.g. the far side of a coupling capacitor whose load is left out. The
    transient's matrix is singular on such a net; :meth:`Circuit._setup` ties each to ground
    through ``RSHUNT``."""
    parent: dict[str, str] = {}

    def find(n):
        while parent.setdefault(n, n) != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    nodes = []
    for e in elements:
        ns = ["GND" if n in E.GROUND else n for n in e.nodes]
        nodes += ns
        if isinstance(e, (E.Capacitor, E.ISource, E.RFPort)) or (
                isinstance(e, E.SeriesRLC) and e.c):
            continue
        if isinstance(e, E.Amplifier):  # inputs draw no current: only out and the pole are held
            ns = ["GND", ns[3], ns[6]]
        if isinstance(e, E.IdealTransformer):  # each winding is isolated from the others
            for i in range(0, len(ns), 2):
                parent[find(ns[i + 1])] = find(ns[i])
            continue
        if type(e).__name__ == "MOSFET":  # the gate has no DC path to the channel
            parent[find(ns[4])] = find(ns[1])
            ns = [ns[0], ns[2], ns[3], ns[5]]
        for a in ns[1:]:
            parent[find(a)] = find(ns[0])
    root = find("GND")
    return sorted({n for n in nodes if n != "GND" and find(n) != root})


def held_nets(elements) -> dict:
    """{net: [elements]} for nets a supply holds against ground: an ideal voltage source to
    ground (or to a net already held), a regulator's output referred to ground. At RF such a net
    is an AC ground (see ``Circuit._partition``)."""
    held: dict[str, list] = {}
    grew = True
    while grew:
        grew = False
        for e in elements:
            if isinstance(e, E.VSource):
                p, n = e.nodes[0], e.nodes[1]
                for a, b in ((p, n), (n, p)):
                    if a not in E.GROUND and (b in E.GROUND or b in held) and e not in held.get(a, []):
                        held.setdefault(a, []).append(e)
                        grew = True
            elif isinstance(e, E.Regulator) and e.nodes[2] in E.GROUND:
                out = e.nodes[1]
                if e not in held.get(out, []):
                    held.setdefault(out, []).append(e)
                    grew = True
    return held


class Circuit:
    def __init__(self, name: str = "circuit"):
        self.name = name
        self.blocks: dict[str, Block] = {}
        self._auto = 0

    def add(self, block: Block) -> Block:
        if block.name in self.blocks:
            raise ValueError(f"duplicate block name {block.name!r}")
        self.blocks[block.name] = block
        return block

    def connect(self, *pins: BoundPin, name: str | None = None) -> str:
        if name is None:
            self._auto += 1
            name = f"N{self._auto}"
        for p in pins:
            p.block._nets[p.name] = name
        return name

    # elaboration ---------------------------------------------------------------------------------
    def _elaborate(self):
        self._elements: list[E.Element] = []
        self._watches: list = []
        analog_nets, digital_nets, rf_nets, bus_nets = {}, {}, {}, {}
        by_domain = {"analog": analog_nets, "digital": digital_nets, "rf": rf_nets,
                     "transaction": bus_nets}
        for blk in self.blocks.values():
            for pname, pin in blk.pins().items():
                net = blk._nets.get(pname)
                if net is None:
                    continue
                by_domain[pin.domain].setdefault(net, []).append(f"{blk.name}.{pname}")
        for g in E.GROUND:
            rf_nets.pop(g, None)
        rf_digital = set(rf_nets) & set(digital_nets)
        if rf_digital:
            net = min(rf_digital)
            raise ValueError(f"net {net!r} joins RF pins {rf_nets[net]} and digital pins "
                             f"{digital_nets[net]}; an RF net cannot carry logic levels.")
        for other, label in ((analog_nets, "analog"), (digital_nets, "digital"), (rf_nets, "RF")):
            mixed = set(bus_nets) & set(other)
            if mixed:
                net = min(mixed)
                raise ValueError(
                    f"net {net!r} joins Bus (transaction-level) pins {bus_nets[net]} and "
                    f"{label} pins {other[net]}. Put a transactor block between them (a "
                    f"protocol adapter that turns transfers into pin activity and back).")
        clash = set(analog_nets) & set(digital_nets)
        if clash:
            net = min(clash)
            raise ValueError(
                f"net {net!r} joins analog pins {analog_nets[net]} and digital pins "
                f"{digital_nets[net]}. Put a bridge block between them (a driver such as AM26C31, "
                f"or a receiver such as AM26C32 or a Schmitt-trigger part).")
        for blk in self.blocks.values():
            b = Builder(self, blk)
            blk.build(b)
            blk.setup_power(b)
        self.analog_nets = analog_nets
        self.digital_nets = digital_nets
        self.rf_nets = rf_nets
        self.bus_nets = bus_nets

    def _partition(self):
        """Split elements into the transient side and the RF (envelope) side.

        Decisions: vault/Milestones/M6-rf/Decisions/RF - envelope.md (the split) and
        "RF - bias feeds" in the same folder (DC on RF nets). The RF domain is every RF pin's
        net and every net joined to one through passives. It does not grow past a net a
        supply holds (a voltage source to ground, a regulator's output): at the carrier that
        net is an AC ground, the far end of a bias choke. Then, by superposition (the passives
        are linear):

        - RF blocks (S-parameter N-ports, RF sources and loads): RF side only;
        - an element whose nets are all in the RF domain: RF side, and also the transient side
          when its part of the domain is DC-fed (a held net or a DC element in it), so the
          transient solves the bias on those nets; a nonlinear one (a diode on an RF net) is
          linearised on the RF side at the transient's operating point;
        - an element that touches the RF domain only at held nets (a logic part's supply pin,
          the regulator holding the rail): transient side, and the held net gets an AC short
          to ground on the RF side;
        - an element marked ``dc_only`` (an RF block's own supply draw): transient side only;
        - any other element that spans RF and non-RF nets is an error.
        """
        rf = set(self.rf_nets)
        passive = (E.Resistor, E.Capacitor, E.Inductor, E.CoupledInductors, E.IdealTransformer,
                   E.SeriesRLC, E.TLine)
        rf_only = (E.RFPort, E.SParamElement)

        def nets_of(e):
            return {n for n in e.nodes if n not in E.GROUND}

        held = held_nets(self._elements)
        held_set = set(held)
        # Lumped and distributed passives carry the RF domain onto their other nets (matching
        # networks, filters, bias chokes); a held net joins it but carries it no further.
        grew = True
        while grew:
            grew = False
            for e in self._elements:
                if isinstance(e, passive) and not e.dc_only:
                    nets = nets_of(e)
                    if (nets & rf) - held_set and not nets <= rf:
                        rf |= nets
                        grew = True
        # a block's own internal nodes (a diode's node behind its RS) follow its element into
        # the domain when every pin net of the element is in it
        pin_nets = {n for blk in self.blocks.values() for n in blk._nets.values()}
        grew = True
        while grew:
            grew = False
            for e in self._elements:
                nets = nets_of(e)
                ext = nets & pin_nets
                if ext and ext <= rf and not nets <= rf and not (nets - ext) & pin_nets:
                    rf |= nets
                    grew = True
        self.rf_nets_all = rf
        # parts of the RF domain joined through passives and DC elements: DC-fed when one
        # holds a held net or a non-passive, non-RF element
        parent = {n: n for n in rf}

        def find(n):
            while parent[n] != n:
                parent[n] = parent[parent[n]]
                n = parent[n]
            return n

        inside_el, fed_roots = [], set()
        for e in self._elements:
            nets = nets_of(e)
            if not nets or not nets <= rf or isinstance(e, rf_only) or e.dc_only:
                continue
            inside_el.append(e)
            ns = sorted(nets)
            for a in ns[1:]:
                parent[find(a)] = find(ns[0])
        for e in inside_el:
            if not isinstance(e, passive):
                fed_roots.add(find(min(nets_of(e))))
        fed_roots |= {find(n) for n in held_set & rf}
        tran, rf_el, both, grounded = [], [], [], set()
        for e in self._elements:
            nets = nets_of(e)
            inside = nets & rf
            if not inside or (e.dc_only and not isinstance(e, rf_only)):
                tran.append(e)
            elif inside == nets:
                if isinstance(e, rf_only):
                    rf_el.append(e)
                elif find(min(nets)) in fed_roots:
                    tran.append(e)
                    rf_el.append(e)
                    both.append(e)
                else:
                    rf_el.append(e)
            elif not isinstance(e, rf_only) and inside <= held_set:
                tran.append(e)  # behind the AC ground of a held net
                grounded |= inside
            else:
                raise ValueError(
                    f"{e.name} (block {getattr(e, 'block', '?')}) joins RF nets "
                    f"{sorted(inside)} and non-RF nets {sorted(nets - inside)}. RF nets (an RF "
                    f"pin's net and every net joined to it through R, L, C or lines) carry an "
                    f"envelope in transient; a DC feed reaches them through a passive (a bias "
                    f"choke or resistor) from a net a supply or regulator holds.")
        # a held net whose holder stays on the transient side is an AC short on the RF side
        on_rf = {id(e) for e in rf_el}
        for n in sorted(grounded):
            if not any(id(h) in on_rf for h in held[n]):
                g = E.VSource(f"ACGND:{n}", n, "GND", 0.0)
                g.block = f"ACGND:{n}"
                rf_el.append(g)
        self._rf_both = both
        dc_nets = {n for e in tran for n in nets_of(e)}
        for p, n, *_rest, name in self._watches:
            for x in (p, n):
                if x in rf and x not in dc_nets:
                    raise ValueError(f"{name}: a watch on RF net {x!r}, which carries no DC "
                                     f"(only an envelope)")
        return tran, rf_el

    def nodes(self, elements=None) -> list[str]:
        seen = {}
        for e in self._elements if elements is None else elements:
            for n in e.nodes:
                if n not in E.GROUND:
                    seen.setdefault(n, None)
        return list(seen)

    def _setup(self, opts, partition=False):
        """Elaborate, build the engine and wire the digital side (shared by run and AC).

        With ``partition`` the engine gets only the transient side; the RF side is kept in
        ``self._rf_elements`` for the envelope solve.
        """
        self._elaborate()
        elements = self._elements
        self._rf_elements = []
        if partition and self.rf_nets:
            elements, self._rf_elements = self._partition()
        if partition:  # transient: lossy lines become their fitted passive networks
            elements = [x for e in elements
                        for x in (e.transient_form(opts.line_fmax)
                                  if hasattr(e, "transient_form") else [e])]
        self.floating = floating_nets(elements)
        if self.floating:  # a net reached only through capacitors has no DC level: tie it
            elements = [*elements, *(E.Resistor(f"RSHUNT_{n}", n, "GND", RSHUNT)
                                     for n in self.floating)]
        kernel = Kernel()
        for blk in self.blocks.values():
            blk._kernel = kernel
        node_names = self.nodes(elements)
        index = {n: i for i, n in enumerate(node_names)}

        def ix(n):
            return -1 if n in E.GROUND else index[n]

        # a watch marked optional (a part's supply watch) on a net no analog element touches
        # has no voltage to read: it is left out, and the part keeps its default state
        watches = [Watch(ix(p), ix(n), hi, lo, fn, init, name)
                   for p, n, hi, lo, fn, init, name in self._watches
                   if not getattr(fn, "optional", False)
                   or all(x in E.GROUND or x in index for x in (p, n))]
        engine = Engine(elements, node_names, kernel, watches, opts)
        for blk in self.blocks.values():
            pins = blk.pins()
            for pname, pin in pins.items():
                net = blk._nets.get(pname)
                if net is not None and pin.domain == "transaction":
                    kernel.add_port(net, (blk.name, pname))
            for pname, fn in blk.handlers():
                net = blk._nets.get(pname)
                if net is None:
                    continue
                if pins[pname].domain == "transaction":
                    kernel.listen_transactions(net, (blk.name, pname), fn)
                else:
                    kernel.listen(net, fn)
            proc = getattr(blk, "process", None)
            if proc is not None and inspect.iscoroutinefunction(proc):
                kernel.start(proc())
        return engine, kernel, watches, node_names, index

    # small-signal frequency domain ---------------------------------------------------------------
    def ac(self, freqs, inject, gmin=1e-12):
        """Small-signal node voltages for AC current injections at the DC operating point.

        ``inject`` maps a net (or a ``(p, n)`` pair) to a complex current pushed into p and out of
        n. Returns :class:`quirket.rf.analysis.ACResult`.
        """
        from quirket.rf.analysis import ac

        return ac(self, freqs, inject, gmin=gmin)

    def sparams(self, freqs, ports, z0=50.0, gmin=1e-12, unknown_tol_db=None, at=None,
                result=None):
        """S-parameters seen at ``ports`` (nets or ``(p, n)`` pairs) with reference ``z0``.

        Returns :class:`quirket.rf.Network`. Each port is terminated in its reference impedance.

        ``unknown_tol_db``: where an S-parameter block is used outside its data range (a network
        made with :meth:`Network.extended`), re-solve with that block replaced there by a
        matched absorber, an open, a short and (two-ports) a thru; ``Network.unknown`` is True
        for every entry and frequency that any of them moves by more than this many dB.

        ``at`` (with the run's ``result``): linearise the last run at that time instead of at
        a fresh t = 0 operating point, every switch, driver and source in its state then
        (:meth:`Engine.linearise_at`). Needs a run whose engine holds every element (no RF
        partition).
        """
        from quirket.rf.analysis import sparams

        return sparams(self, freqs, ports, z0=z0, gmin=gmin, unknown_tol_db=unknown_tol_db,
                       at=at, result=result)

    def noise(self, freqs, out, ref=None, input=None, temp=300.15, gmin=1e-12):
        """Small-signal noise at the DC operating point: output density of ``v(out) - v(ref)``,
        each element's share, input-referred density when ``input`` names a voltage source.
        Returns :class:`quirket.core.noise.NoiseResult`."""
        from quirket.core.noise import noise

        return noise(self, freqs, out, ref=ref, input=input, temp=temp, gmin=gmin)

    # run -----------------------------------------------------------------------------------------
    def run(self, stop: float, record=None, method="trap", reltol=1e-3, abstol_v=1e-6,
            abstol_i=1e-9, max_step=None, first_step=1e-12, lte_factor=1.0,
            rf_points: int = 401, settle_logic: bool = False,
            digital_lookahead: bool = True, line_fmax: float | None = None) -> Result:
        """Transient run. With RF pins present, the RF nets are solved as a complex envelope
        after the transient (``res.rf``, at ``rf_points`` uniform times plus every RF state
        change); see :mod:`quirket.rf.envelope`.

        ``digital_lookahead`` (default): a digital event that changes nothing analog does not
        stop the analog step; False lands the analog solve on every event time (the old,
        slower behaviour, kept to check the fast one against)."""
        opts = Options(method, reltol, abstol_v, abstol_i, max_step, first_step,
                       lte_factor=lte_factor, settle_logic=settle_logic,
                       digital_lookahead=digital_lookahead, line_fmax=line_fmax)
        engine, kernel, watches, node_names, index = self._setup(opts, partition=True)
        ac_only = [e.name for e in engine.el if e.ac_only]
        if ac_only:
            raise ValueError(
                f"{', '.join(ac_only[:5])}: frequency-domain only (S-parameter or lossy-line "
                f"elements on non-RF nets); wire them with RF pins to use them in the envelope, "
                f"or use Circuit.ac / Circuit.sparams.")
        if record == "all":
            rec_nets = list(node_names)
        elif record is None:
            rec_nets = [n for n in node_names if "." not in n]
        else:
            rec_nets = list(record)
        for blk in self.blocks.values():  # RF blocks read their analog controls from the record
            if hasattr(blk, "rf_update"):
                for pname, pin in blk.pins().items():
                    net = blk._nets.get(pname)
                    if pin.domain == "analog" and net in index and net not in rec_nets:
                        rec_nets.append(net)
        for e in getattr(self, "_rf_both", []):  # the RF side linearises these at the run's bias
            if e.nonlinear or e.has_charge:
                rec_nets += [n for n in e.nodes if n in index and n not in rec_nets]
        cols = [index[n] for n in rec_nets]
        names = list(rec_nets)
        for e in self._elements:
            if isinstance(e, E.VSource) or (record == "all" and e.n_branch):
                for k, col in enumerate(e.br):
                    cols.append(col)
                    names.append(f"#i:{e.name}" + (f":{k}" if k else ""))
        times, rec = engine.run(stop, np.array(cols, dtype=int))
        self.engine = engine
        res = Result(self, times, rec, names, kernel, engine, stop)
        res.watches = watches
        res.rf = None
        if self._rf_elements:
            from quirket.rf.envelope import solve_envelope

            res.rf = solve_envelope(self, res, self._rf_elements, n_points=rf_points)
        return res

    def harmonic_balance(self, f0: float, n_harm: int = 7, reltol=1e-4, abstol_v=1e-6,
                         abstol_i=1e-10, max_newton=100, gmin=1e-12, settle_logic=False):
        """A :class:`quirket.core.hb.HarmonicBalance` on this circuit at carrier ``f0`` with
        harmonics 0 to ``n_harm``: ``.steady()`` for the periodic steady state,
        ``.envelope(stop, step)`` for the device-level circuit envelope."""
        from quirket.core.hb import HarmonicBalance

        opts = Options("trap", reltol, abstol_v, abstol_i, None, 1e-12, max_newton=max_newton,
                       gmin=gmin, settle_logic=settle_logic)
        engine, *_ = self._setup(opts)
        self.engine = engine
        return HarmonicBalance(engine, f0, n_harm)

    def run_envelope(self, stop: float, f0: float, harmonics: int = 7, step: float | None = None,
                     method: str = "gear2", reltol=1e-3, abstol_v=1e-6, abstol_i=1e-10,
                     gmin=1e-12, settle_logic=False, **_ignored) -> Result:
        """A run as a device-level circuit envelope (:mod:`quirket.core.hb`): every net carries
        harmonics 0 to ``harmonics`` of ``f0`` that change from slow step to slow step
        (``step``, default stop / 2000, rounded to whole carrier periods). The Result's
        voltages are each step's period mean (harmonic 0); ``res.carrier`` holds the whole
        periodic solution (``.harmonics(net)``, ``.amplitude(net, k)``)."""
        hb = self.harmonic_balance(f0, harmonics, reltol=reltol, abstol_v=abstol_v,
                                   abstol_i=abstol_i, gmin=gmin, settle_logic=settle_logic)
        engine = self.engine
        env = hb.envelope(stop, step or stop / 2000.0, method=method)
        names = list(engine.node_names)
        rec = env.samples.mean(axis=1)[:, : len(names)]
        engine.stats.update(hb.stats)
        res = Result(self, env.times, rec, names, engine.kernel, engine, stop)
        res.watches = engine.watches
        res.rf = None
        res.carrier = env
        return res

    # SPICE export ----------------------------------------------------------------------------------
    def spice(self, title=None, stop=None, options="", maxstep=None, save=None) -> str:
        """The same netlist as SPICE text (call after ``run`` so driver PWLs hold the run's edges)."""

        if not hasattr(self, "_elements"):
            self._elaborate()  # a circuit not yet run or swept
        nm = spice_namer()
        self.spice_names = nm.names

        lines = [f"* {title or self.name} (generated by quirket.Circuit.spice)"]
        models = []
        for e in self._elements:
            for ln in e.spice(nm):
                if ln[1:].startswith(e.name):  # "V<name>..." : the name may hold spaces
                    ln = ln[0] + re.sub(r"[^A-Za-z0-9_]", "_", e.name) + ln[1 + len(e.name):]
                parts = ln.split(" ", 1)
                lines.append(re.sub(r"[^A-Za-z0-9_]", "_", parts[0]) + " " + parts[1])
            models += e.spice_models()
        lines += models
        if save:
            lines.append(".save " + " ".join(f"v({nm(n)})" for n in save))
        if options:
            lines.append(f".options {options}")
        if stop is not None:
            ms = f" {maxstep:.6g}" if maxstep else ""
            lines.append(f".tran {stop / 1000:.6g} {stop:.6g} 0{ms}")
        lines.append(".end")
        return "\n".join(lines) + "\n"
