"""Simple digital stimulus blocks."""

from __future__ import annotations

from quirket.core.block import Block, Digital, Param


class Pattern(Block):
    """Drives OUT through ``levels`` at ``times`` (seconds), starting from ``init``."""

    OUT = Digital(out=True)

    init = Param(0, "", "level at t = 0")
    times = Param((), "s", "edge times")
    levels = Param((), "", "level after each edge")

    async def process(self):
        self.OUT.set(self.init)
        t_prev = 0.0
        for t, lv in zip(self.times, self.levels):
            await self.delay(t - t_prev)
            t_prev = t
            self.OUT.set(lv)
