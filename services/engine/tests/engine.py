"""The agent with real storage in a folder, over the small repository of ``handmade.py``. The models are scripted.

``Services`` puts the same parts together, but it also cleans up in Neo4j, and the tests share one server.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Iterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from neo4j import AsyncDriver

from blast_radius.agent.llm import ChatModel
from blast_radius.agent.runner import AgentDeps, AgentRunner
from blast_radius.gate import ModelGate
from blast_radius.graph.load import delete_snapshot, ensure_schema
from blast_radius.graph.store import GraphReader, GraphWriter, connect, wait_until_ready
from blast_radius.hub import EventHub
from blast_radius.models.api import CreateRunRequest, SignoffRequest, SignoffResponse
from blast_radius.models.domain import ActorKind, Decision, PendingSignoff, RunSummary
from blast_radius.ollama import ChatStream
from blast_radius.retrieval.config import default_config
from blast_radius.retrieval.service import Retriever
from blast_radius.scripted import HashingEmbedder, ScriptedChat
from blast_radius.settings import Settings
from blast_radius.storage.audit import AuditLog
from blast_radius.storage.db import Database
from blast_radius.storage.runs import RunStore
from blast_radius.tracing import Tracing
from tests.conftest import TestServer
from tests.handmade import handmade, load_snapshot

TICKET = "The stored invoice total is wrong after rounding"


async def _load(server: TestServer, snapshot: str, *, delete: bool = False) -> None:
    async with connect(server.uri, server.password) as driver:
        assert await wait_until_ready(driver, 60)
        writer = GraphWriter(driver)
        await delete_snapshot(writer, snapshot)
        if not delete:
            await ensure_schema(writer)
            ir = handmade(snapshot)
            vectors = (await HashingEmbedder().documents([chunk.text for chunk in ir.chunks])).vectors
            await load_snapshot(writer, ir, vectors, embedding_model="scripted", embedding_digest="scripted")


@contextmanager
def indexed(server: TestServer, snapshot: str) -> Iterator[None]:
    asyncio.run(_load(server, snapshot))
    try:
        yield
    finally:
        asyncio.run(_load(server, snapshot, delete=True))


class StuckWriter(ScriptedChat):
    """Begins a plan and does not get any further until it is let go."""

    def __init__(self) -> None:
        super().__init__()
        self.is_writing, self.go = asyncio.Event(), asyncio.Event()

    def answer(
        self, prompt: str, *, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> ChatStream:
        stream = super().answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)

        async def pieces() -> AsyncGenerator[str]:
            async for piece in stream:
                yield piece
                if "steps" in schema["properties"]:
                    self.is_writing.set()
                    await self.go.wait()

        return ChatStream(pieces(), stream.stats)


@dataclass(frozen=True, slots=True)
class Engine:
    snapshot: str
    runner: AgentRunner
    runs: RunStore
    audit: AuditLog
    gate: ModelGate
    tracing: Tracing

    async def start(self, ticket: str = TICKET, *, actor: ActorKind = "human", inject_fault: bool = False) -> str:
        request = CreateRunRequest(
            snapshot=self.snapshot, ticket=ticket, channels=["lexical", "graph"], inject_fault=inject_fault
        )
        return (await self.runner.submit(request, actor=actor)).id

    async def question(self, run_id: str) -> PendingSignoff:
        """Wait for the next brief."""
        run = await self.runner.wait(run_id)
        assert run.status == "awaiting_signoff", run
        asked = (await self.runs.detail(run_id)).pending
        assert asked
        return asked

    async def decide(
        self, run_id: str, decision: Decision, *, actor: ActorKind = "human", **fields: Any
    ) -> SignoffResponse:
        """Wait for the next brief and answer it."""
        asked = await self.question(run_id)
        request = SignoffRequest(
            decision=decision, interrupt_id=asked.interrupt_id, brief_sha256=asked.brief_sha256, **fields
        )
        return await self.runner.decide(run_id, request, actor=actor)

    async def review(self, run_id: str) -> RunSummary:
        """Send the first brief back and approve the second, from wherever the run is."""
        while (run := await self.runner.wait(run_id)).status == "awaiting_signoff":
            if run.revision == 1:
                await self.decide(run_id, "bounce", feedback="Also change the tests.")
            else:
                await self.decide(run_id, "approve")
        return run


@asynccontextmanager
async def engine(
    folder: Path, driver: AsyncDriver, snapshot: str, *, chat: ChatModel | None = None, hub: EventHub | None = None
) -> AsyncIterator[Engine]:
    """What a process has that works in this folder. Ends with a look at the audit log, whatever the test was about."""
    graph, hub, gate = GraphReader(driver), hub or EventHub(), ModelGate()

    async def retriever() -> Retriever:
        return Retriever(graph, HashingEmbedder(), default_config())

    async with AsyncExitStack() as on_exit:
        db = await Database.open(folder / "blast.db")
        on_exit.push_async_callback(db.close)
        tracing = Tracing(folder / "traces.db", keep_content=True)
        on_exit.callback(tracing.close)
        runs, audit = RunStore(db), AuditLog(db)
        runner = await AgentRunner.open(
            AgentDeps(
                settings=Settings(),
                db=db,
                runs=runs,
                audit=audit,
                graph=graph,
                retriever=retriever,
                chat=chat or ScriptedChat(),
                hub=hub,
                gate=gate,
                tracing=tracing,
                checkpoints=folder / "checkpoints.db",
            )
        )
        on_exit.push_async_callback(runner.close)
        on_exit.push_async_callback(hub.close)
        yield Engine(snapshot, runner, runs, audit, gate, tracing)
        assert (await audit.verify()).intact
