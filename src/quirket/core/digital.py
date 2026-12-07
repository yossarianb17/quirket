"""Event-driven digital kernel.

Digital nets carry levels ``0``, ``1``, ``'Z'`` (undriven), ``'X'`` (unknown or contention) and
the weak levels ``'L'``/``'H'`` (pull resistors). Each driver of a net is tracked separately and
the net level is resolved from all of them: strong levels win over weak ones, disagreeing strong
levels give ``'X'``.

Blocks talk to the kernel through pins: ``pin.set(level, after=dt)`` schedules a driver change
(transport delay), ``@Block.on(pin)`` callbacks run on every change of the resolved level, and
``async def process(self)`` coroutines ``await self.delay(dt)`` or ``await self.edge(pin)``.
Analog-to-digital bridges (``Builder.watch``) post events here with interpolated times.
"""

from __future__ import annotations

import heapq
import itertools
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any


class Delay:
    def __init__(self, dt: float):
        if dt < 0:
            raise ValueError("delay must be >= 0")
        self.dt = dt

    def __await__(self):
        return (yield self)


class Transaction:
    """One transfer on a transaction-level bus (a ``Bus`` pin's net): a packet, a burst, a
    register write. ``kind`` names it (``"write"``, ``"frame"``, ...), ``data`` is whatever the
    blocks agree on (bytes, an int, a dict), ``meta`` holds extra fields (address, flags).
    ``t_start`` is when the sender put it on the bus, ``t_end = t_start + duration`` when the
    receivers get it (the time the transfer takes on the wire)."""

    __slots__ = ("data", "kind", "meta", "sender", "t_end", "t_start")

    def __init__(self, kind="", data=None, meta=None, sender="", t_start=0.0, t_end=0.0):
        self.kind, self.data, self.meta = kind, data, dict(meta or {})
        self.sender, self.t_start, self.t_end = sender, float(t_start), float(t_end)

    @property
    def duration(self) -> float:
        return self.t_end - self.t_start

    def summary(self) -> dict:
        """JSON-safe form (bytes as hex) for saved runs and the viewer."""
        def safe(v):
            if isinstance(v, (bytes, bytearray)):
                return {"hex": bytes(v).hex()}
            if isinstance(v, (int, float, str, bool)) or v is None:
                return v
            if isinstance(v, (list, tuple)):
                return [safe(x) for x in v]
            if isinstance(v, dict):
                return {str(k): safe(x) for k, x in v.items()}
            return repr(v)
        return {"kind": self.kind, "data": safe(self.data), "meta": safe(self.meta),
                "sender": self.sender, "t_start": self.t_start, "t_end": self.t_end}

    def __repr__(self):
        return (f"<Transaction {self.kind or '-'} {self.data!r} from {self.sender} "
                f"{self.t_start:.6g}..{self.t_end:.6g} s>")


class WaitTransaction:
    def __init__(self, port):
        self.port = port

    def __await__(self):
        return (yield self)


class WaitEdge:
    def __init__(self, net: str, level=None):
        self.net, self.level = net, level

    def __await__(self):
        return (yield self)


def resolve(levels) -> Any:
    strong = {lv for lv in levels if lv in (0, 1, "X")}
    if strong:
        return strong.pop() if len(strong) == 1 else "X"
    weak = {lv for lv in levels if lv in ("L", "H")}
    if weak:
        return {"L": 0, "H": 1}[weak.pop()] if len(weak) == 1 else "X"
    return "Z"


def resolve_weak(levels, rs) -> Any:
    """Like :func:`resolve`, but weak levels that disagree are settled by their resistances
    when every one has one (``rs``, same order as ``levels``; None where unknown): the pulls
    form a divider between the two rails, read as 1 at 70 % of the rail or more and 0 at 30 %
    or less (CMOS input levels), 'X' between. A 1 k pull-down against a 100 k pull-up reads 0."""
    levels, rs = list(levels), list(rs)
    lv = resolve(levels)
    if lv != "X" or any(v in (0, 1, "X") for v in levels):
        return lv
    g = {"H": 0.0, "L": 0.0}
    for v, r in zip(levels, rs, strict=True):
        if v in g:
            if not r or r <= 0:
                return "X"
            g[v] += 1.0 / r
    frac = g["H"] / (g["H"] + g["L"])
    return 1 if frac >= 0.7 else 0 if frac <= 0.3 else "X"


class Kernel:
    """Time-ordered event queue shared with the analog engine."""

    def __init__(self):
        self.now = 0.0
        self._q: list = []
        self._seq = itertools.count()
        self._drivers: dict[str, dict] = defaultdict(dict)
        self._weak_r: dict[str, dict] = defaultdict(dict)  # net -> driver -> pull resistance
        self._level: dict[str, Any] = {}
        self._listeners: dict[str, list[Callable]] = defaultdict(list)
        self._driver_listeners: dict[str, list[Callable]] = defaultdict(list)
        self._waiters: dict[str, list] = defaultdict(list)
        self.history: dict[str, list[tuple[float, Any]]] = defaultdict(list)
        self.late_events = 0
        self.n_events = 0
        # transaction-level buses: every port's inbox, a net's ports and its delivered transfers
        self._ports: dict[str, list] = defaultdict(list)
        self._inbox: dict[Any, deque] = defaultdict(deque)
        self._txn_waiters: dict[Any, list] = defaultdict(list)
        self._txn_listeners: dict[str, list] = defaultdict(list)
        self._txn_listened: set = set()  # ports with a handler keep no inbox
        self.transactions: dict[str, list[Transaction]] = defaultdict(list)
        self.probe: Callable | None = None  # net -> volts, set by the analog engine as it runs
        self.rewind_hooks: list[Callable] = []  # fn(dt): blocks' own time records move too

    def voltage(self, net: str):
        """The analog voltage of ``net`` at the last accepted time point; None before the
        operating point is solved (or with no analog engine)."""
        return self.probe(net) if self.probe is not None else None

    # nets -------------------------------------------------------------------------------------
    def level(self, net: str):
        return self._level.get(net, "Z")

    def level_without(self, net: str, driver):
        """The level ``net`` would resolve to without ``driver``'s contribution (a bridge that
        both reads a net and feeds its analog level back onto it)."""
        return self._resolve(net, without=driver)

    def _resolve(self, net, without=None):
        items = [(d, lv) for d, lv in self._drivers[net].items() if d is not without]
        rs = self._weak_r.get(net, {})
        return resolve_weak((lv for _, lv in items), (rs.get(d) for d, _ in items))

    def strong_without(self, net: str, driver) -> bool:
        """Whether any driver of ``net`` but ``driver`` holds a strong level (0, 1, 'X')."""
        return any(lv in (0, 1, "X") for d, lv in self._drivers[net].items() if d is not driver)

    def listen_drivers(self, net: str, fn: Callable):
        """Call ``fn(driver, level, t)`` on every driver change of ``net``, whether or not the
        resolved level changes."""
        self._driver_listeners[net].append(fn)

    def listen(self, net: str, fn: Callable):
        self._listeners[net].append(fn)

    def drive(self, net: str, driver, level, after: float = 0.0, r: float | None = None,
              gate=None):
        """``r``: for a weak level, the pull's resistance (see :func:`resolve_weak`).
        ``gate(level, r)``: asked when the drive lands; False holds it back (a part whose
        supply is below its operating range, :class:`quirket.core.block.Powered`)."""
        if level not in (0, 1, "Z", "X", "L", "H"):
            level = 1 if level else 0

        def land():
            if gate is None or gate(level, r):
                self._apply(net, driver, level, r)
        self.schedule(self.now + after, land)

    def _apply(self, net, driver, level, r=None):
        self._drivers[net][driver] = level
        if r is None:
            self._weak_r[net].pop(driver, None)
        else:
            self._weak_r[net][driver] = float(r)
        for fn in list(self._driver_listeners.get(net, ())):
            fn(driver, level, self.now)
        new = self._resolve(net)
        old = self._level.get(net, "Z")
        if new == old and self.history[net]:
            return
        self._level[net] = new
        self.history[net].append((self.now, new))
        for fn in list(self._listeners[net]):
            fn(new, self.now)
        waiters, keep = self._waiters[net], []
        for coro, want in waiters:
            if want is None or want == new:
                self.schedule(self.now, lambda c=coro, v=new: self._step(c, v))
            else:
                keep.append((coro, want))
        self._waiters[net] = keep

    # transaction-level buses -------------------------------------------------------------------
    def add_port(self, net: str, port):
        """Register a ``Bus`` pin (``port`` = (block, pin)) on a bus net: it gets every transfer
        another port of the net sends."""
        if port not in self._ports[net]:
            self._ports[net].append(port)

    def listen_transactions(self, net: str, port, fn: Callable):
        """Call ``fn(txn, t)`` when a transfer from another port arrives on ``net``."""
        self._txn_listeners[net].append((port, fn))
        self._txn_listened.add(port)

    def send(self, net: str, port, txn: Transaction, after: float = 0.0, duration: float = 0.0):
        """Put ``txn`` on ``net`` from ``port`` ``after`` seconds from now; every other port of
        the net gets it ``duration`` later (in its inbox, and through its listeners)."""
        if after < 0 or duration < 0:
            raise ValueError("after and duration must be >= 0")
        txn.sender = f"{port[0]}.{port[1]}" if isinstance(port, tuple) else str(port)
        txn.t_start = self.now + after
        txn.t_end = txn.t_start + duration
        self.schedule(txn.t_end, lambda: self._deliver(net, port, txn))

    def _deliver(self, net, sender, txn):
        self.transactions[net].append(txn)
        for port in self._ports.get(net, ()):
            if port == sender:
                continue
            waiters = self._txn_waiters.get(port)
            if waiters:
                coro = waiters.pop(0)
                self.schedule(self.now, lambda c=coro, v=txn: self._step(c, v))
            elif port not in self._txn_listened:
                self._inbox[port].append(txn)
        for port, fn in list(self._txn_listeners.get(net, ())):
            if port != sender:
                fn(txn, self.now)

    def _receive(self, coro, port):
        box = self._inbox.get(port)
        if box:
            txn = box.popleft()
            self.schedule(self.now, lambda: self._step(coro, txn))
        else:
            self._txn_waiters[port].append(coro)

    # events -------------------------------------------------------------------------------------
    def schedule(self, t: float, fn: Callable):
        if t < self.now:
            self.late_events += 1
            t = self.now
        heapq.heappush(self._q, (t, next(self._seq), fn))

    def next_time(self) -> float:
        return self._q[0][0] if self._q else float("inf")

    def run_next(self) -> float:
        """Process the earliest queued event alone; returns its time (inf with none queued)."""
        if not self._q:
            return float("inf")
        te, _, fn = heapq.heappop(self._q)
        if te < self.now - 1e-15:
            self.late_events += 1
        self.now = max(self.now, te)
        self.n_events += 1
        fn()
        return te

    def run_until(self, t: float, eps: float = 1e-18):
        """Process every event at or before ``t``."""
        while self._q and self._q[0][0] <= t + eps:
            te, _, fn = heapq.heappop(self._q)
            if te < self.now - 1e-15:
                self.late_events += 1
            self.now = max(self.now, te)
            self.n_events += 1
            fn()
        self.now = max(self.now, t)

    def rewind(self, dt: float):
        """Move the clock back by ``dt`` (after the logic settled before t = 0): queued events
        and recorded history move with it, none earlier than 0."""
        if dt <= 0:
            return
        self._q = [(max(0.0, t - dt), k, fn) for t, k, fn in self._q]
        heapq.heapify(self._q)
        for net, h in self.history.items():
            self.history[net] = [(max(0.0, t - dt), v) for t, v in h]
        for lst in self.transactions.values():
            for x in lst:
                x.t_start, x.t_end = max(0.0, x.t_start - dt), max(0.0, x.t_end - dt)
        for fn in self.rewind_hooks:
            fn(dt)
        self.now = max(0.0, self.now - dt)

    # processes ----------------------------------------------------------------------------------
    def start(self, coro):
        self.schedule(self.now, lambda: self._step(coro, None))

    def _step(self, coro, value):
        try:
            req = coro.send(value)
        except StopIteration:
            return
        if isinstance(req, Delay):
            self.schedule(self.now + req.dt, lambda: self._step(coro, None))
        elif isinstance(req, WaitEdge):
            self._waiters[req.net].append((coro, req.level))
        elif isinstance(req, WaitTransaction):
            self._receive(coro, req.port)
        else:
            raise TypeError(f"process awaited {req!r}; use self.delay(), self.edge() or "
                            f"self.PORT.receive()")
