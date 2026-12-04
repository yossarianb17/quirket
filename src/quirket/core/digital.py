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
from collections import defaultdict
from collections.abc import Callable
from typing import Any


class Delay:
    def __init__(self, dt: float):
        if dt < 0:
            raise ValueError("delay must be >= 0")
        self.dt = dt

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


class Kernel:
    """Time-ordered event queue shared with the analog engine."""

    def __init__(self):
        self.now = 0.0
        self._q: list = []
        self._seq = itertools.count()
        self._drivers: dict[str, dict] = defaultdict(dict)
        self._level: dict[str, Any] = {}
        self._listeners: dict[str, list[Callable]] = defaultdict(list)
        self._driver_listeners: dict[str, list[Callable]] = defaultdict(list)
        self._waiters: dict[str, list] = defaultdict(list)
        self.history: dict[str, list[tuple[float, Any]]] = defaultdict(list)
        self.late_events = 0
        self.n_events = 0
        self.probe: Callable | None = None  # net -> volts, set by the analog engine as it runs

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
        return resolve(lv for d, lv in self._drivers[net].items() if d is not driver)

    def listen_drivers(self, net: str, fn: Callable):
        """Call ``fn(driver, level, t)`` on every driver change of ``net``, whether or not the
        resolved level changes."""
        self._driver_listeners[net].append(fn)

    def listen(self, net: str, fn: Callable):
        self._listeners[net].append(fn)

    def drive(self, net: str, driver, level, after: float = 0.0):
        if level not in (0, 1, "Z", "X", "L", "H"):
            level = 1 if level else 0
        self.schedule(self.now + after, lambda: self._apply(net, driver, level))

    def _apply(self, net, driver, level):
        self._drivers[net][driver] = level
        for fn in list(self._driver_listeners.get(net, ())):
            fn(driver, level, self.now)
        new = resolve(self._drivers[net].values())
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

    # events -------------------------------------------------------------------------------------
    def schedule(self, t: float, fn: Callable):
        if t < self.now:
            self.late_events += 1
            t = self.now
        heapq.heappush(self._q, (t, next(self._seq), fn))

    def next_time(self) -> float:
        return self._q[0][0] if self._q else float("inf")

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
        else:
            raise TypeError(f"process awaited {req!r}; use self.delay() or self.edge()")
