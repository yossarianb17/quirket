"""Protocol registry: pin-level stimulus and decoders for serial and parallel interfaces.

A :class:`Protocol` describes one interface once: its signal roles (``SCK``, ``MOSI``...),
its settings, how a transmitter puts a :class:`~quirket.core.digital.Transaction` on the pins
(``transmit``) and how a receiver turns pin activity back into transactions (``on_edge``).
From that one description Quirket makes

* a **transactor** block (:func:`transactor`): ``Bus`` pin ``IN`` in, the protocol's pins out,
  so a transaction-level model (an FPGA, a host) can drive real pins where they matter;
* a **monitor** block (:func:`monitor`): the protocol's pins in, decoded transactions out on
  ``Bus`` pin ``OUT`` (and kept in ``.decoded``), for checks inside a run or a receiver model;
* a **decoder** of a finished run (:func:`decode`): the same receiver replayed on recorded
  digital traces, for tests and the app;
* a **bench drive** (``{protocol = "spi", data = "9F 00; 03 00 10", pins = {...}}``).

Built in: ``uart``, ``spi``, ``qspi``, ``rgmii`` (Ethernet frames). Register more with
:func:`register` (a project's own Python), or from an installed package through the entry
point group ``quirket.protocols``. Nothing here knows a board.
Decision: vault/Milestones/M8-mixed-signal/Decisions/Digital - protocols.md.
"""

from __future__ import annotations

from typing import Any, ClassVar

from quirket.core.block import Analog, Block, Bus, Digital, Param
from quirket.core.digital import Kernel, Transaction

_REGISTRY: dict[str, type[Protocol]] = {}
_LOADED_ENTRY_POINTS = False


class Protocol:
    """One interface. Subclasses set ``name``, ``outputs`` (roles a transmitter drives),
    ``inputs`` (roles it reads back, e.g. MISO), ``params`` ({name: (default, unit, text)})
    and ``idle`` ({role: level at rest}), and implement ``transmit`` and ``on_edge``.

    ``transmit(ctx, txn)`` is a coroutine run in the transactor: ``ctx.out(role, level)``,
    ``ctx.read(role)``, ``await ctx.delay(dt)``, ``ctx.p(name)`` for a setting. It may store
    what it read in ``txn.meta``.

    ``on_edge(ctx, state, role, level, t)`` runs in a monitor on every level change of any
    role; ``state`` is a dict the protocol owns, ``ctx.emit(txn)`` publishes a decoded
    transaction, ``ctx.after(dt, fn)`` calls ``fn()`` later, ``ctx.read(role)`` reads a pin.

    ``duration(txn, params)`` estimates the pin time of one transaction (bench drawings).
    """

    name: ClassVar[str] = ""
    outputs: ClassVar[tuple[str, ...]] = ()
    inputs: ClassVar[tuple[str, ...]] = ()
    params: ClassVar[dict[str, tuple[Any, str, str]]] = {}
    idle: ClassVar[dict[str, Any]] = {}

    @classmethod
    def roles(cls) -> tuple[str, ...]:
        return cls.outputs + cls.inputs

    async def transmit(self, ctx, txn: Transaction):
        raise NotImplementedError

    def on_edge(self, ctx, state: dict, role: str, level, t: float):
        raise NotImplementedError

    def duration(self, txn: Transaction, params: dict) -> float:
        return 0.0

    def idle_levels(self, params: dict) -> dict:
        """Levels the transmitter's outputs rest at (``idle`` unless a setting changes them)."""
        return dict(self.idle)

    @staticmethod
    def parse(text: str) -> list[bytes]:
        """A script ``"9F 00 00; 03 00 10"``: one transaction per ``;``, hex bytes."""
        out = []
        for part in str(text).split(";"):
            part = part.strip()
            if part:
                try:
                    out.append(bytes.fromhex(part))
                except ValueError:
                    raise ValueError(f"protocol data {part!r}: hex bytes, transactions split "
                                     f"by ';'") from None
        return out


def register(cls: type[Protocol]) -> type[Protocol]:
    """Add a protocol (usable as a class decorator). A name already taken is replaced."""
    if not cls.name:
        raise ValueError(f"{cls.__name__}: a protocol needs a name")
    _REGISTRY[cls.name] = cls
    _TRANSACTORS.pop(cls.name, None)
    _MONITORS.pop(cls.name, None)
    return cls


def _entry_points():
    global _LOADED_ENTRY_POINTS
    if _LOADED_ENTRY_POINTS:
        return
    _LOADED_ENTRY_POINTS = True
    from importlib.metadata import entry_points

    for ep in entry_points(group="quirket.protocols"):
        obj = ep.load()
        if isinstance(obj, type) and issubclass(obj, Protocol):
            register(obj)


def get(name: str) -> type[Protocol]:
    _entry_points()
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"no protocol {name!r}; known: {', '.join(names())}") from None


def names() -> list[str]:
    _entry_points()
    return sorted(_REGISTRY)


# blocks made from a protocol -----------------------------------------------------------------
_TRANSACTORS: dict[str, type[Block]] = {}
_MONITORS: dict[str, type[Block]] = {}


class _ProtocolBlock(Block):
    category = "ic"
    protocol: ClassVar[type[Protocol]]

    def p(self, name):
        return self._params[name]

    def settings(self) -> dict:
        return {k: self._params[k] for k in self.protocol.params}

    def read(self, role):
        pin = self.pin(role)
        return pin.value if pin.connected else "Z"

    def after(self, dt, fn):
        self._kernel.schedule(self._kernel.now + dt, fn)


class TransactorBase(_ProtocolBlock):
    """Transactions in on ``IN`` (or from ``script``), the protocol's pins out. Where its
    outputs meet analog parts, they drive from ``VCC`` / ``GND`` (connect ``VCC`` to the
    logic supply) through ``r_oh`` / ``r_ol``, as any logic output does."""

    IN = Bus()
    VCC = Analog()
    GND = Analog()
    out_rail = "VCC"
    out_gnd = "GND"
    script = Param((), "", "transactions to send without an IN bus: bytes, or text '9F 00; 03'")
    start_at = Param(0.0, "s", "time of the first scripted transaction")
    gap = Param(0.0, "s", "idle time between scripted transactions")

    def out(self, role, level):
        pin = self.pin(role)
        if pin.connected:
            pin.set(level)

    async def process(self):
        proto = self.protocol()
        self.sent: list[Transaction] = []
        rest = proto.idle_levels(self.settings())
        for role in self.protocol.outputs:
            self.out(role, rest.get(role, 0))
        script = self.script
        if isinstance(script, str):
            script = Protocol.parse(script)
        if script:
            await self.delay(float(self.start_at))
            for data in script:
                txn = data if isinstance(data, Transaction) else Transaction("", bytes(data))
                txn.t_start, txn.sender = self.now, self.name
                await proto.transmit(self, txn)
                txn.t_end = self.now
                self.sent.append(txn)
                if float(self.gap):
                    await self.delay(float(self.gap))
            return
        if not self.IN.connected:
            return
        while True:
            txn = await self.IN.receive()
            t0 = self.now
            await proto.transmit(self, txn)
            self.sent.append(Transaction(txn.kind, txn.data, txn.meta, self.name, t0, self.now))


class MonitorBase(_ProtocolBlock):
    """The protocol's pins in, decoded transactions out on ``OUT`` and in ``.decoded``."""

    OUT = Bus()

    def emit(self, txn: Transaction):
        txn.sender = txn.sender or self.name
        if not hasattr(self, "decoded"):
            self.decoded = []
        self.decoded.append(txn)
        if self.OUT.connected and self._kernel is not None:
            self.OUT.send(txn.data, kind=txn.kind, **txn.meta)

    def _edge(self, role, level, t):
        if not hasattr(self, "_state"):
            self._state, self._proto = {}, self.protocol()
            self.decoded = getattr(self, "decoded", [])
        self._proto.on_edge(self, self._state, role, level, t)


def _params(proto) -> dict:
    return {k: Param(v, u, d) for k, (v, u, d) in proto.params.items()}


def transactor(name: str) -> type[Block]:
    """The transactor block class for protocol ``name`` (made once, then cached)."""
    proto = get(name)
    cls = _TRANSACTORS.get(name)
    if cls is None:
        attrs = {"protocol": proto, "__doc__": f"{proto.name} transactor: Bus IN to pins "
                 f"{', '.join(proto.roles())} (quirket.digital.protocols)."}
        attrs.update({r: Digital(out=True) for r in proto.outputs})
        attrs.update({r: Digital() for r in proto.inputs})
        attrs.update(_params(proto))
        cls = type(f"{proto.__name__}Transactor", (TransactorBase,), attrs)
        _TRANSACTORS[name] = cls
    return cls


def monitor(name: str) -> type[Block]:
    """The monitor (decoder) block class for protocol ``name`` (made once, then cached)."""
    proto = get(name)
    cls = _MONITORS.get(name)
    if cls is None:
        attrs = {"protocol": proto, "__doc__": f"{proto.name} monitor: pins "
                 f"{', '.join(proto.roles())} to Bus OUT (quirket.digital.protocols)."}
        for r in proto.roles():
            pin = Digital()
            attrs[r] = pin

            def handler(self, level, t, _role=r):
                self._edge(_role, level, t)

            handler._quirket_on = [pin]
            attrs[f"_on_{r}"] = handler
        attrs.update(_params(proto))
        cls = type(f"{proto.__name__}Monitor", (MonitorBase,), attrs)
        _MONITORS[name] = cls
    return cls


def decode(name: str, traces: dict, until: float | None = None, **settings) -> list[Transaction]:
    """Decode recorded traces after a run: ``traces`` maps each role to a
    :class:`~quirket.core.waveform.DigitalTrace` (``res.d(net)``) or a list of ``(t, level)``;
    roles left out read as unconnected. The monitor's own receiver is replayed on them."""
    mon = monitor(name)("DECODE", **{r: r for r in traces}, **settings)
    k = Kernel()
    mon._kernel = k
    for pname, fn in mon.handlers():
        if pname in traces:
            k.listen(pname, fn)
    t_end = 0.0
    for role, tr in traces.items():
        events = getattr(tr, "events", tr)
        for t, lv in events:
            k.schedule(float(t), lambda r=role, v=lv: k._apply(r, "trace", v))
            t_end = max(t_end, float(t))
    k.run_until(t_end if until is None else until)
    k.run_until((t_end if until is None else until) + 1.0)  # let pending timers finish
    return list(getattr(mon, "decoded", []))


from quirket.digital.protocols import ethernet, spi, uart  # noqa: F401  (built-ins register)

__all__ = ["MonitorBase", "Protocol", "TransactorBase", "decode", "get", "monitor", "names",
           "register", "transactor"]
