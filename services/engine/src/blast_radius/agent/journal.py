"""The event log of a run, as the steps of the agent write it.

An event is in the database before its step goes on, and LangGraph saves a step only after it has returned. So a
checkpoint never knows about anything that the log does not. If the process dies in between, the step runs again, and
its ``step.started`` takes back what the first try had sent.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from blast_radius.agent.state import AgentState
from blast_radius.hub import EventHub
from blast_radius.models.domain import Model, StepName
from blast_radius.models.events import StepFinished, StepStarted
from blast_radius.storage.db import Database
from blast_radius.storage.runs import RunStore
from blast_radius.tracing import span


class Journal:
    def __init__(self, db: Database, runs: RunStore, hub: EventHub) -> None:
        self._db = db
        self._runs = runs
        self._hub = hub

    async def write(self, event: type[Model], run_id: str, **fields: Any) -> None:
        async with self._db.transaction() as tx:
            await self._runs.append(event, run_id, on=tx, **fields)
        await self._hub.publish()

    @asynccontextmanager
    async def step(self, name: StepName, state: AgentState) -> AsyncIterator[Step]:
        """Everything inside belongs to this step. One that fails or is stopped never says that it has finished."""
        run_id = state["run_id"]
        which = {"step": name, "revision": state["revision"], "attempt": state["attempt"]}
        await self.write(StepStarted, run_id, **which)
        step = Step(self, run_id, name)
        started = time.perf_counter()
        with span(name, "step", revision=state["revision"], attempt=state["attempt"]):
            yield step
        ms = (time.perf_counter() - started) * 1000
        await self.write(StepFinished, run_id, **which, ms=ms, summary=step.summary)


class Step:
    """A step at work."""

    def __init__(self, journal: Journal, run_id: str, name: StepName) -> None:
        self._journal = journal
        self._run_id = run_id
        self.name = name
        self.summary = ""
        """What came out of it, in a few words. The page shows them next to the step."""

    async def send(self, event: type[Model], **fields: Any) -> None:
        await self._journal.write(event, self._run_id, **fields)
