"""Registers repositories and indexes them, one at a time, keeping a record of every pass."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from blast_radius.errors import BlastError, Conflict
from blast_radius.gate import ModelGate
from blast_radius.graph.load import delete_snapshot
from blast_radius.graph.store import GraphWriter
from blast_radius.hub import EventHub
from blast_radius.ingest.gitsource import GitRepository
from blast_radius.ingest.pipeline import Pipeline, index_version, new_steps
from blast_radius.models.domain import IngestRun, IngestStep
from blast_radius.retrieval.embedder import Embedder
from blast_radius.settings import Settings
from blast_radius.storage.snapshots import SnapshotStore

_log = logging.getLogger(__name__)


class IngestService:
    def __init__(
        self,
        *,
        writer: GraphWriter,
        snapshots: SnapshotStore,
        embedder: Callable[[], Awaitable[Embedder]],
        settings: Settings,
        gate: ModelGate,
        hub: EventHub,
    ) -> None:
        self._writer = writer
        self._snapshots = snapshots
        self._embedder = embedder
        self._settings = settings
        self._gate = gate
        self._hub = hub
        self._registering = asyncio.Lock()
        self._one_at_a_time = asyncio.Lock()
        self._running: dict[str, tuple[IngestRun, Path, asyncio.Task[None]]] = {}
        """By snapshot. Those that wait for their turn are in here too."""

    async def start(self, path: str, ref: str = "HEAD", *, is_demo: bool = False) -> IngestRun:
        """Check the path and the ref, then index in the background and return the record of that pass.

        If the same commit is already indexed with the current parser and model, the returned record is already done.
        """
        repo = await GitRepository.open(path)
        commit = await repo.resolve(ref)
        embedder = await self._embedder()
        async with self._registering:
            name = await self._name(repo)
            snapshot = f"{name}@{commit[:12]}"
            if snapshot in self._running:
                return self._running[snapshot][0]
            now = datetime.now(UTC)
            run = IngestRun(
                id=uuid4().hex,
                snapshot=snapshot,
                name=name,
                commit=commit,
                ref=ref,
                status="pending",
                steps=new_steps(),
                started_at=now,
            )
            known = await self._snapshots.find(snapshot)
            if known is not None and known.index_version == index_version(embedder):
                if is_demo and not known.is_demo:
                    await self._snapshots.save(known.model_copy(update={"is_demo": True}), repo.root)
                run.status, run.finished_at = "done", now
                for step in run.steps:
                    step.status, step.detail = "done", "Indexed before."
                await self._save(run)
                return run
            await self._save(run)
            task = asyncio.create_task(self._index(run, repo.root, embedder, is_demo=is_demo))
            self._running[snapshot] = run, repo.root, task
            return run.model_copy(deep=True)

    async def remove(self, snapshot: str) -> None:
        """Delete a snapshot from Neo4j and from the list."""
        async with self._registering:
            await self._snapshots.get(snapshot)
            if snapshot in self._running:
                raise Conflict(f"{snapshot} is being indexed. Wait until that is done.")
            await self._snapshots.delete(snapshot)
            await delete_snapshot(self._writer, snapshot)
        await self._hub.publish()

    async def recover(self) -> None:
        """Mark passes that a previous process left unfinished as failed. Indexing again is cheap: vectors are kept."""
        ours = {run.id for run, _, _ in self._running.values()}
        for run in await self._snapshots.unfinished_ingests():
            if run.id not in ours:
                await self._fail(run, "Blast Radius was stopped before this was finished. Start it again.")

    async def close(self) -> None:
        """Stop the pass that is running, if any."""
        tasks = [task for _, _, task in self._running.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _name(self, repo: GitRepository) -> str:
        """The name of the folder, with a few characters of its path when another repository has that name already."""
        owners = {
            snapshot.name: await self._snapshots.root_path(snapshot.id) for snapshot in await self._snapshots.all()
        }
        owners |= {run.name: root for run, root, _ in self._running.values()}
        name = repo.name
        if owners.get(name, repo.root) == repo.root:
            return name
        return f"{name}-{hashlib.sha256(str(repo.root).lower().encode()).hexdigest()[:6]}"

    async def _index(self, run: IngestRun, root: Path, embedder: Embedder, *, is_demo: bool) -> None:
        async def report(steps: list[IngestStep]) -> None:
            run.steps = steps
            await self._save(run)

        try:
            async with self._one_at_a_time:
                run.status = "running"
                pipeline = Pipeline(self._writer, embedder, self._settings, self._gate)
                summary = await pipeline.run(
                    root, run.commit, snapshot=run.snapshot, name=run.name, ref=run.ref, report=report
                )
                await self._snapshots.save(summary.model_copy(update={"is_demo": is_demo}), root)
                run.status, run.finished_at = "done", datetime.now(UTC)
                await self._save(run)
        except asyncio.CancelledError:
            await asyncio.shield(self._fail(run, "Blast Radius was stopped before this was finished. Start it again."))
            raise
        except BlastError as error:
            await self._fail(run, error.message)
        except Exception:
            _log.exception("Indexing %s has failed", run.snapshot)
            await self._fail(run, "Something unexpected went wrong. The log of the API has the details.")
        finally:
            del self._running[run.snapshot]

    async def _fail(self, run: IngestRun, reason: str) -> None:
        for step in run.steps:
            if step.status == "running":
                step.status = "failed"
        if any(step.name == "load" and step.status != "pending" for step in run.steps):
            await self._snapshots.delete(run.snapshot)  # it had begun to replace an older index of this commit
        run.status, run.error, run.finished_at = "failed", reason, datetime.now(UTC)
        await self._save(run)

    async def _save(self, run: IngestRun) -> None:
        await self._snapshots.save_ingest(run)
        await self._hub.publish()
