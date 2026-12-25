"""A process that works on a run and dies like in a crash, or that finishes what another one has left behind.

    python -m tests.agent_process <folder> <snapshot> <what>

``os._exit`` ends the process at once: nothing is closed, no ``finally`` runs, nobody gets to say goodbye.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncGenerator, Sequence
from pathlib import Path
from typing import Any

from blast_radius.graph.store import connect
from blast_radius.hub import EventHub
from blast_radius.ollama import ChatStream
from blast_radius.scripted import ScriptedChat
from tests.engine import engine

DIED = 9
DIES = ("in the middle of a step", "while the brief waits", "after a decision was recorded")
FINISHES = "finishes"


class DyingWriter(ScriptedChat):
    """Gets as far as the first words of the plan."""

    def answer(
        self, prompt: str, *, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> ChatStream:
        stream = super().answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)

        async def pieces() -> AsyncGenerator[str]:
            async for piece in stream:
                yield piece
                if "steps" in schema["properties"]:
                    os._exit(DIED)

        return ChatStream(pieces(), stream.stats)


class DyingHub(EventHub):
    """``decide`` tells it about the decision before the agent gets it."""

    is_deadly = False

    async def publish(self) -> None:
        if self.is_deadly:
            os._exit(DIED)
        await super().publish()


async def main(folder: Path, snapshot: str, what: str) -> None:
    hub = DyingHub()
    chat = DyingWriter() if what == DIES[0] else ScriptedChat()
    async with (
        connect(os.environ["TEST_NEO4J_URI"], os.environ["TEST_NEO4J_PASSWORD"]) as driver,
        engine(folder, driver, snapshot, chat=chat, hub=hub) as agent,
    ):
        if what == FINISHES:
            await agent.runner.recover()
            for run in await agent.runs.recent():
                await agent.review(run.id)
            return
        run_id = await agent.start()
        await agent.question(run_id)
        if what == DIES[2]:
            hub.is_deadly = True
            await agent.decide(run_id, "bounce", feedback="Also change the tests.")
        os._exit(DIED)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), sys.argv[2], sys.argv[3]))
