"""One job at a time on the graphics card.

Two runs that take turns on it make each other lose Ollama's prompt cache, and a request that waits inside Ollama looks
like a model that has stopped answering. So the waiting happens here, in the order of arrival, where it can be shown.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class ModelGate:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._waiting = 0

    @property
    def ahead(self) -> int:
        """How many jobs would go first if another one joined the queue now."""
        return self._waiting + int(self._lock.locked())

    @asynccontextmanager
    async def turn(self) -> AsyncIterator[None]:
        """Wait for the card and keep it until the block ends. Start any time limit inside the block, not outside."""
        self._waiting += 1
        try:
            await self._lock.acquire()
        finally:
            self._waiting -= 1
        try:
            yield
        finally:
            self._lock.release()
