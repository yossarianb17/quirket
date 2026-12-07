"""Blocks, pins and parameters: the pin API v0.1 (vault/Milestones/M0-setup/Baselines/Pin API sketch.md).

A block is a Python class for one part. Pins are class attributes (``Analog()``, ``Digital()``),
parameters are ``Param(value, unit, description)``. On an instance, ``self.A`` is a bound pin
that knows its net once the block sits in a circuit.
"""

from __future__ import annotations

from typing import Any


class Pin:
    """Pin descriptor. Subclasses set the domain."""

    domain = "analog"

    def __init__(self, out: bool = False, number: str | None = None):
        self.out = out
        self.number = number
        self.name: str = ""

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, inst, owner):
        if inst is None:
            return self
        return inst._bound_pin(self.name)


class Analog(Pin):
    domain = "analog"


class Digital(Pin):
    """A logic pin. ``open_drain``: an output that only pulls low (I2C SDA/SCL, open-drain
    flags); on an analog net it is bridged as a switch to ground, read back as the net's level.
    Where an output meets analog parts its block's ``out_rail``/``out_gnd`` pins and
    ``r_oh``/``r_ol``/``t_out`` (class or Param values) set the analog drive
    (``quirket.library.bridge_analog_outputs``)."""

    domain = "digital"

    def __init__(self, out: bool = False, number: str | None = None, open_drain: bool = False):
        super().__init__(out=out or open_drain, number=number)
        self.open_drain = open_drain


class RF(Pin):
    """RF port: an analog pin whose net carries a complex envelope at a carrier in transient.

    Nets with an RF pin form the RF domain. Analog pins may share them (lumped matching parts);
    an element must sit wholly inside or wholly outside the RF domain. In AC and S-parameter
    analysis RF nets are ordinary nets.
    """

    domain = "rf"


class Bus(Pin):
    """Transaction-level port: the blocks on its net exchange whole transfers
    (:class:`quirket.core.digital.Transaction`: a packet, a burst, a register access) instead
    of pin levels. ``self.PORT.send(data, kind=..., duration=dt)`` puts one on the bus; every
    other ``Bus`` pin of the net gets it ``duration`` later, through ``await self.PORT.receive()``
    (a FIFO per port, nothing is missed) or an ``@Block.on(PORT)`` handler ``(txn, t)``.
    Transfers cost the analog solve nothing. A protocol adapter block (a transactor) turns
    transfers into pin activity and back where the detail matters."""

    domain = "transaction"


class Param:
    """A datasheet number with unit and description. Override per instance by keyword."""

    def __init__(self, value: Any, unit: str = "", description: str = ""):
        self.value = value
        self.unit = unit
        self.description = description
        self.name = ""

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, inst, owner):
        if inst is None:
            return self
        return inst._params[self.name]


class Diff:
    """Voltage between two analog pins, ``self.A - self.B``."""

    def __init__(self, p: BoundPin, n: BoundPin):
        self.p, self.n = p, n


class BoundPin:
    """A pin on a block instance. Analog pins resolve to a net name; digital pins carry levels."""

    def __init__(self, block: Block, name: str, pin: Pin):
        self.block, self.name, self.pin = block, name, pin

    @property
    def net(self) -> str:
        net = self.block._nets.get(self.name)
        if net is None:
            raise ValueError(f"pin {self.block.name}.{self.name} is not connected")
        return net

    @property
    def connected(self) -> bool:
        return self.name in self.block._nets

    def __sub__(self, other: BoundPin) -> Diff:
        return Diff(self, other)

    def __repr__(self):
        return f"<pin {self.block.name}.{self.name}>"

    # digital side -------------------------------------------------------------------------
    def set(self, level, after: float = 0.0, r: float | None = None):
        """Drive a digital output pin to ``level`` (0, 1, 'Z', 'X', or weak 'H' / 'L') ``after``
        seconds from now. ``r``: a weak level's pull resistance, so that disagreeing pulls
        settle as a divider would."""
        kernel = self.block._kernel
        if kernel is None:
            raise RuntimeError("set() is only valid while the circuit runs")
        if not self.connected:
            return
        gate = getattr(self.block, "_power_gate", None)
        kernel.drive(self.net, (self.block.name, self.name), level, after, r=r,
                     gate=None if gate is None else (lambda lv, rr: gate(self.name, lv, rr)))

    # transaction-level side (Bus pins) ----------------------------------------------------
    def send(self, data=None, kind: str = "", after: float = 0.0, duration: float = 0.0,
             **meta):
        """Put a transfer on this ``Bus`` pin's net ``after`` seconds from now; the other ports
        get it ``duration`` later. Returns the :class:`Transaction`."""
        from quirket.core.digital import Transaction

        kernel = self.block._kernel
        if kernel is None:
            raise RuntimeError("send() is only valid while the circuit runs")
        if self.pin.domain != "transaction":
            raise TypeError(f"{self!r} is not a Bus pin")
        txn = Transaction(kind, data, meta)
        if self.connected:
            kernel.send(self.net, (self.block.name, self.name), txn, after, duration)
        return txn

    def receive(self):
        """``await self.PORT.receive()``: the next transfer that reached this port (FIFO)."""
        from quirket.core.digital import WaitTransaction

        if self.pin.domain != "transaction":
            raise TypeError(f"{self!r} is not a Bus pin")
        return WaitTransaction((self.block.name, self.name))

    @property
    def value(self):
        kernel = self.block._kernel
        if kernel is None or not self.connected:
            return "X"
        return kernel.level(self.net)


CONFIDENCE = {
    "measured": "fitted to a measurement of this part or design",
    "maker model": "the maker's own SPICE or S-parameter model",
    "datasheet typ": "typical figures from the datasheet",
    "fitted": "free parameters fitted to datasheet curves or tables",
    "bounds": "datasheet limits only: results are bounds, run at the corners",
    "corners": "a corner of a datasheet range, chosen by the bench",
    "physics": "from geometry and material data, no part datasheet",
    "assumed": "no source: a stated assumption, results are indicative only",
}
"""Model confidence, strongest first. A result inherits the weakest confidence on its path."""


class Block:
    """Base class for every part.

    ``Block("U1", A="TXD", Y="TXA", t_pd=10e-9)``: keyword arguments that name a pin wire it to
    a net; keyword arguments that name a ``Param`` override it.

    ``category``: what the part is (``"switch"``, ``"filter"``, ``"ic"``, ...; the ids in
    ``quirket.app.model.TYPES``), for how the app draws and groups it. Left empty, the app works it
    out from the class name and the reference designator.

    ``confidence``: how far the model can be trusted, one of :data:`CONFIDENCE` (``""``: not
    stated). A block whose figures depend on its parameters (a corner, a fitted value) says so
    in :meth:`trust`.
    """

    category: str = ""
    confidence: str = ""

    def trust(self) -> str:
        """This instance's confidence (see :data:`CONFIDENCE`); the class's by default."""
        return type(self).confidence

    def __init__(self, name: str, **kwargs):
        self.name = name
        self._nets: dict[str, str] = {}
        self._params: dict[str, Any] = {}
        self._kernel = None
        self._bound: dict[str, BoundPin] = {}
        pins, params = self.pins(), self.params()
        for pname, p in params.items():
            self._params[pname] = p.value
        for key, val in kwargs.items():
            if key in pins:
                if val is not None:
                    self._nets[key] = str(val)
            elif key in params:
                self._params[key] = val
            else:
                raise TypeError(f"{type(self).__name__} {name}: no pin or parameter {key!r}")

    # introspection --------------------------------------------------------------------------
    @classmethod
    def pins(cls) -> dict[str, Pin]:
        out: dict[str, Pin] = {}
        for klass in reversed(cls.__mro__):
            for k, v in vars(klass).items():
                if isinstance(v, Pin):
                    out[k] = v
        return out

    @classmethod
    def params(cls) -> dict[str, Param]:
        out: dict[str, Param] = {}
        for klass in reversed(cls.__mro__):
            for k, v in vars(klass).items():
                if isinstance(v, Param):
                    out[k] = v
        return out

    @classmethod
    def datasheet_table(cls) -> str:
        rows = [f"| {n} | {p.value} | {p.unit} | {p.description} |" for n, p in cls.params().items()]
        return "| param | value | unit | description |\n|---|---|---|---|\n" + "\n".join(rows)

    def _bound_pin(self, name: str) -> BoundPin:
        bp = self._bound.get(name)
        if bp is None:
            bp = BoundPin(self, name, self.pins()[name])
            self._bound[name] = bp
        return bp

    def pin(self, name: str) -> BoundPin:
        return self._bound_pin(name)

    # hooks a part may define ------------------------------------------------------------------
    def build(self, b) -> None:
        """Describe the analog insides with ready-made pieces (runs once)."""

    @staticmethod
    def on(pin: Pin):
        """Decorator: run the method on every change of ``pin``: ``method(self, level, t)``."""

        def deco(fn):
            fn._quirket_on = getattr(fn, "_quirket_on", []) + [pin]
            return fn

        return deco

    def setup_power(self, b) -> None:
        """Called by the circuit after :meth:`build`: a part that declares a supply
        (:class:`Powered`) watches it here. Nothing for other parts."""

    def handlers(self):
        for klass in type(self).__mro__:
            for attr, fn in vars(klass).items():
                for pin in getattr(fn, "_quirket_on", []):
                    yield pin.name, getattr(self, attr)

    def extra_signals(self, stop: float) -> dict:
        """Extra signals this block reports after a run to ``stop``: ``{name: (t, y, unit)}``,
        each on its own time base. They are saved with the run and listed in the viewer."""
        return {}

    # process helpers (await inside ``async def process``) ---------------------------------
    def delay(self, dt: float):
        from quirket.core.digital import Delay

        return Delay(dt)

    def edge(self, pin: BoundPin, level=None):
        from quirket.core.digital import WaitEdge

        return WaitEdge(pin.net, level)

    def voltage(self, pin) -> float | None:
        """An analog pin's voltage now, from the digital side: a part whose timing depends on its
        supply, or a converter sampling its input, reads it here. Between analog time points
        the engine solves the step at this instant (``Engine._digital_in_step``). None before
        the operating point."""
        k = self._kernel
        if k is None or not pin.connected:
            return None
        return k.voltage(pin.net)

    @property
    def now(self) -> float:
        return self._kernel.now if self._kernel else 0.0

    def __repr__(self):
        return f"<{type(self).__name__} {self.name}>"


class Powered:
    """Mixin for a part whose logic needs its supply: list it before :class:`Block`
    (``class SN74LVC1G14(Powered, Block)``). ``POWER`` names the supply pin and its reference.

    With ``vcc_min`` set (the data sheet's lowest operating supply), the part watches
    ``V(supply) - V(reference)``: below ``vcc_min`` its digital outputs show ``unpowered``
    (``"X"`` unknown, ``0`` low or ``"Z"`` off) and what its logic drives meanwhile is held
    back; when the supply comes back above ``vcc_min + vcc_hyst`` each output takes the level
    its logic last asked for (unknown if it asked for none). A part whose state does not
    survive losing power (a flip-flop) overrides :meth:`on_power`. With ``vcc_min`` None, the
    supply pin unconnected or on a net no analog element touches (no voltage to read), the part
    is always powered (the behaviour before this existed).
    Decision: vault/Milestones/M8-mixed-signal/Decisions/Parts - supply behaviour.md."""

    POWER: tuple = ("VCC", "GND")
    vcc_min = Param(None, "V", "lowest supply the logic works at (None: not modelled)")
    vcc_hyst = Param(0.0, "V", "supply hysteresis: powered again above vcc_min + vcc_hyst")
    unpowered = Param("X", "", "what the outputs show below vcc_min: X, 0 or Z")

    def setup_power(self, b) -> None:
        self._power_gate = None
        if self.vcc_min is None:
            return
        sup, ref = (self.pin(n) for n in self.POWER)
        if not sup.connected:
            return
        if str(self.unpowered) not in ("X", "0", "Z"):
            raise ValueError(f"{self.name}: unpowered is X, 0 or Z (got {self.unpowered!r})")
        self.powered, self._wanted = True, {}
        self._power_gate = self._gate
        lo = float(self.vcc_min)
        def change(level, t):
            self._power_change(bool(level), t)
        change.optional = True  # a supply net nothing analog touches: no voltage, powered
        b.watch(sup - ref if ref.connected else sup, lo + float(self.vcc_hyst), lo, change,
                init=1)

    def _gate(self, pin, level, r):
        """At the moment an output's drive lands: note it, and let it through when powered."""
        self._wanted[pin] = (level, r)
        return self.powered

    def _outputs(self):
        return [n for n, p in self.pins().items() if p.domain == "digital" and p.out
                and self.pin(n).connected]

    def _power_change(self, powered, t):
        if powered != self.powered:
            self.powered = powered
            self.on_power(powered, t)

    def on_power(self, powered: bool, t: float) -> None:
        """The supply crossed ``vcc_min``: outputs to ``unpowered``, or back to what the logic
        last asked for."""
        k = self._kernel
        off = {"X": "X", "0": 0, "Z": "Z"}[str(self.unpowered)]
        for n in self._outputs():
            level, r = (off, None) if not powered else self._wanted.get(n, ("X", None))
            k.drive(self.pin(n).net, (self.name, n), level, 0.0, r=r)
