"""Wakes up whoever is following a run or an ingest.

The database is the source of truth. The hub carries no data, it only says "look again", so a follower that is slow,
or that connects late, misses nothing.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress


class EventHub:
    def __init__(self) -> None:
        self._changed = asyncio.Condition()
        self._version = 0
        self._closing = False

    @property
    def version(self) -> int:
        """Read this before reading the database, then pass it to :meth:`wait`. That order loses no wake-up."""
        return self._version

    @property
    def closing(self) -> bool:
        return self._closing

    async def publish(self) -> None:
        """Call after the transaction with the news has been committed."""
        async with self._changed:
            self._version += 1
            self._changed.notify_all()

    async def wait(self, seen: int, seconds: float) -> bool:
        """True as soon as something was published after ``seen`` or the hub is closing; False when time is up."""
        with suppress(TimeoutError):
            async with asyncio.timeout(seconds), self._changed:
                await self._changed.wait_for(lambda: self._version != seen or self._closing)
                return True
        return False

    async def close(self) -> None:
        async with self._changed:
            self._closing = True
            self._changed.notify_all()
