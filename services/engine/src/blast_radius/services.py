"""Puts the parts together. The API, the command line and the tests all start here.

Opening does no work that needs Neo4j or Ollama, so the API can answer, and say what is still missing, while those two
are starting.
"""

from __future__ import annotations

import asyncio
import os
import platform
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Self

from neo4j import AsyncDriver
from neo4j.exceptions import AuthError

import blast_radius
from blast_radius.agent.llm import ChatModel, OllamaChat
from blast_radius.agent.runner import AgentDeps, AgentRunner
from blast_radius.errors import BlastError, Unavailable
from blast_radius.gate import ModelGate
from blast_radius.graph import queries as q
from blast_radius.graph.load import delete_snapshot, ensure_schema
from blast_radius.graph.store import GraphReader, GraphWriter, connect, server_version, wait_until_ready
from blast_radius.hub import EventHub
from blast_radius.ingest.pipeline import Pipeline
from blast_radius.ingest.service import IngestService
from blast_radius.models.api import ComponentStatus, SystemStatus
from blast_radius.models.domain import SnapshotSummary
from blast_radius.ollama import OllamaClient
from blast_radius.paths import Paths
from blast_radius.retrieval.config import default_config
from blast_radius.retrieval.embedder import Embedder, OllamaEmbedder
from blast_radius.retrieval.service import Retriever
from blast_radius.runtime import egress
from blast_radius.runtime.neo4j_server import read_password
from blast_radius.scripted import HashingEmbedder, ScriptedChat
from blast_radius.settings import Settings
from blast_radius.storage.audit import AuditLog
from blast_radius.storage.db import Database
from blast_radius.storage.embeddings import EmbeddingCache
from blast_radius.storage.runs import RunStore
from blast_radius.storage.snapshots import SnapshotStore
from blast_radius.tracing import Tracing

_STATUS_SECONDS = 1.5


@dataclass(slots=True)
class Services:
    settings: Settings
    paths: Paths
    hub: EventHub
    gate: ModelGate
    db: Database
    runs: RunStore
    audit: AuditLog
    snapshots: SnapshotStore
    graph: GraphReader
    ollama: OllamaClient
    chat: ChatModel
    tracing: Tracing
    ingest: IngestService
    runner: AgentRunner
    _driver: AsyncDriver
    _models: _Models
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    is_up: bool = False
    """Neo4j answers and the work of an earlier process has been taken over."""
    _status: tuple[float, SystemStatus] | None = None
    _status_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @classmethod
    @asynccontextmanager
    async def open(
        cls, settings: Settings, paths: Paths, *, scripted: bool = False, neo4j_password: str | None = None
    ) -> AsyncIterator[Self]:
        """``scripted`` replaces both models with canned answers. It is an argument on purpose: a setting left behind
        in a file must never be able to turn a real run into a scripted one."""
        paths.ensure()
        async with AsyncExitStack() as on_exit:  # closes in reverse order, also when opening stops half way
            db = await Database.open(paths.database)
            on_exit.push_async_callback(db.close)
            ollama = OllamaClient(settings.ollama_url, keep_alive=settings.keep_alive)
            on_exit.push_async_callback(ollama.close)
            driver = connect(settings.bolt_uri, neo4j_password or read_password(paths.neo4j_auth) or "")
            on_exit.push_async_callback(driver.close)
            tracing = Tracing(paths.traces, keep_content=settings.trace_content)
            on_exit.callback(tracing.close)

            hub, gate = EventHub(), ModelGate()
            runs, audit, snapshots = RunStore(db), AuditLog(db), SnapshotStore(db)
            graph = GraphReader(driver)
            chat: ChatModel = ScriptedChat() if scripted else OllamaChat(ollama, settings)
            models = _Models(graph, ollama, EmbeddingCache(db), settings, scripted=scripted)

            ingest = IngestService(
                writer=GraphWriter(driver),
                snapshots=snapshots,
                embedder=models.embedder,
                settings=settings,
                gate=gate,
                hub=hub,
            )
            on_exit.push_async_callback(ingest.close)
            runner = await AgentRunner.open(
                AgentDeps(
                    settings=settings,
                    db=db,
                    runs=runs,
                    audit=audit,
                    graph=graph,
                    retriever=models.retriever,
                    chat=chat,
                    hub=hub,
                    gate=gate,
                    tracing=tracing,
                    checkpoints=paths.checkpoints,
                )
            )
            on_exit.push_async_callback(runner.close)
            on_exit.push_async_callback(hub.close)
            yield cls(
                settings=settings,
                paths=paths,
                hub=hub,
                gate=gate,
                db=db,
                runs=runs,
                audit=audit,
                snapshots=snapshots,
                graph=graph,
                ollama=ollama,
                chat=chat,
                tracing=tracing,
                ingest=ingest,
                runner=runner,
                _driver=driver,
                _models=models,
            )

    async def retriever(self) -> Retriever:
        return await self._models.retriever()

    async def embedder(self) -> Embedder:
        return await self._models.embedder()

    @asynccontextmanager
    async def temporary_snapshot(self, repository: Path, commit: str) -> AsyncIterator[SnapshotSummary]:
        """A commit that is indexed while the block runs and is not listed anywhere. The evals need dozens of them."""
        writer = GraphWriter(self._driver)
        name = f"eval-{repository.stem}"
        snapshot = f"{name}@{commit[:12]}"
        pipeline = Pipeline(writer, await self._models.embedder(), self.settings, self.gate)
        try:
            yield await pipeline.run(repository, commit, snapshot=snapshot, name=name, ref=commit)
        finally:
            await delete_snapshot(writer, snapshot)

    async def bring_up(self, *, give_up_after: float = float("inf")) -> None:
        """Prepare the database, then continue what an earlier process left unfinished."""
        await self.prepare_graph(give_up_after=give_up_after)
        await self.ingest.recover()
        await self.runner.recover()
        self.is_up = True

    async def prepare_graph(self, *, give_up_after: float = float("inf")) -> None:
        """Wait until Neo4j answers, create the schema, and make its content agree with the list of snapshots."""
        if not await wait_until_ready(self._driver, give_up_after):
            raise Unavailable("Neo4j did not start in time. Run `npm run doctor` to see why.")
        writer = GraphWriter(self._driver)
        await ensure_schema(writer)
        stored = {row["id"]: row["ready"] for row in await self.graph.read(q.LIST_SNAPSHOTS)}
        listed = {snapshot.id for snapshot in await self.snapshots.all()}
        for snapshot in stored.keys() - listed:  # left behind by a pass that did not get to its end
            await delete_snapshot(writer, snapshot)
        for snapshot in listed - {snapshot for snapshot, ready in stored.items() if ready}:
            await self.snapshots.delete(snapshot)  # Neo4j was set up afresh; it has to be indexed again

    # -- status -------------------------------------------------------------------------------------------------------

    async def status(self) -> SystemStatus:
        """What is running. Kept for a moment, because every open page asks once a second."""
        async with self._status_lock:
            if self._status is None or time.monotonic() - self._status[0] > _STATUS_SECONDS:
                self._status = (time.monotonic(), await self._look())
            return self._status[1]

    async def _look(self) -> SystemStatus:
        graph, (server, chat, embedding, digest, ollama) = await asyncio.gather(self._neo4j(), self._ollama())
        components = [ComponentStatus(name="api", state="ready"), graph, server, chat, embedding]
        demo = next((snapshot for snapshot in await self.snapshots.all() if snapshot.is_demo), None)
        if self.settings.demo:
            components.append(await self._demo_index(indexed=demo is not None))
        return SystemStatus(
            ready=all(component.state == "ready" for component in components),
            components=components,
            provider=self.chat.provider,
            model=self.chat.name,
            model_digest=digest,
            versions={
                "blast-radius": blast_radius.__version__,
                "python": platform.python_version(),
                "langgraph": version("langgraph"),
                "neo4j": graph.detail,
                "ollama": ollama or "",
            },
            offline_guard=egress.is_on(),
            demo=self.settings.demo,
            demo_snapshot=demo.id if demo else None,
            pid=os.getpid(),
            started_at=self.started_at.isoformat(),
        )

    async def _neo4j(self) -> ComponentStatus:
        try:
            found = await server_version(self._driver)
        except AuthError:
            return ComponentStatus(name="neo4j", state="down", detail="It refuses our password. Run `npm run setup`.")
        if found is None or not self.is_up:
            return ComponentStatus(name="neo4j", state="starting", detail="Waiting for the graph database.")
        return ComponentStatus(name="neo4j", state="ready", detail=found)

    async def _ollama(self) -> tuple[ComponentStatus, ComponentStatus, ComponentStatus, str | None, str | None]:
        if self.chat.provider == "scripted":
            canned = "Scripted answers, no model is used."
            return (
                ComponentStatus(name="ollama", state="ready", detail=canned),
                ComponentStatus(name="chat_model", state="ready", detail=canned),
                ComponentStatus(name="embedding_model", state="ready", detail=canned),
                None,
                None,
            )
        found = await self.ollama.version()
        if found is None:
            waiting = "Ollama is not running."
            return (
                ComponentStatus(name="ollama", state="starting", detail=waiting),
                ComponentStatus(name="chat_model", state="starting", detail=waiting),
                ComponentStatus(name="embedding_model", state="starting", detail=waiting),
                None,
                None,
            )
        digest: str | None = None
        try:
            info = await self.ollama.model(self.settings.chat_model)
            digest = info.digest
            chat = ComponentStatus(name="chat_model", state="ready", detail=self.settings.chat_model)
        except BlastError as missing:
            chat = ComponentStatus(name="chat_model", state="down", detail=missing.message)
        try:
            await self.ollama.model(self.settings.embedding_model)
            embedding = ComponentStatus(name="embedding_model", state="ready", detail=self.settings.embedding_model)
        except BlastError as missing:
            embedding = ComponentStatus(name="embedding_model", state="down", detail=missing.message)
        return ComponentStatus(name="ollama", state="ready", detail=found), chat, embedding, digest, found

    async def _demo_index(self, *, indexed: bool) -> ComponentStatus:
        if indexed:
            return ComponentStatus(name="demo_index", state="ready")
        latest = await self.snapshots.latest_ingest()
        if latest is not None and latest.status == "failed":
            return ComponentStatus(name="demo_index", state="down", detail=latest.error or "")
        return ComponentStatus(name="demo_index", state="starting", detail="Indexing the demo repository.")


class _Models:
    """Opens the embedding model on first use and remembers it.

    A failure is not remembered: Ollama may be started, or the model installed, while the API is running.
    """

    def __init__(
        self, graph: GraphReader, ollama: OllamaClient, cache: EmbeddingCache, settings: Settings, *, scripted: bool
    ) -> None:
        self._graph = graph
        self._ollama = ollama
        self._cache = cache
        self._settings = settings
        self._scripted = scripted
        self._embedder: Embedder | None = None

    async def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = (
                HashingEmbedder()
                if self._scripted
                else await OllamaEmbedder.open(self._ollama, self._cache, self._settings.embedding_model)
            )
        return self._embedder

    async def retriever(self) -> Retriever:
        return Retriever(self._graph, await self.embedder(), default_config())
