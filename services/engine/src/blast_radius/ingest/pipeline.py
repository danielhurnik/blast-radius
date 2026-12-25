"""Git commit in, indexed snapshot out. A fixed sequence of steps, not an agent."""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import cache
from itertools import batched
from pathlib import Path
from typing import get_args

from blast_radius.errors import IngestFailed
from blast_radius.gate import ModelGate
from blast_radius.graph.load import delete_snapshot, finish_snapshot, write_snapshot
from blast_radius.graph.store import GraphWriter
from blast_radius.ingest.chunker import chunk
from blast_radius.ingest.discover import Discovery, SourceFile, discover
from blast_radius.ingest.filenames import CODE
from blast_radius.ingest.gitsource import GitRepository, split_lines
from blast_radius.ingest.ir import ChunkIR, FileIR, SnapshotIR
from blast_radius.ingest.parsers.records import ParsedFile
from blast_radius.ingest.resolve import resolve
from blast_radius.ingest.worker import parse_files
from blast_radius.models.domain import IngestStep, IngestStepName, SnapshotSummary
from blast_radius.retrieval.embedder import Embedder
from blast_radius.settings import Settings
from blast_radius.storage.embeddings import Vector

_TEXTS_PER_TURN = 64
"""How many pieces are embedded before somebody else may use the graphics card."""

StepReport = Callable[[list[IngestStep]], Awaitable[None]]


def new_steps() -> list[IngestStep]:
    return [IngestStep(name=name) for name in get_args(IngestStepName)]


def index_version(embedder: Embedder) -> str:
    """Two indexes of a commit are the same if their versions are."""
    return f"{_code_version()}-{embedder.digest[:12]}"


@cache
def _code_version() -> str:
    """A hash of the code that decides what is in an index. A number would have to be raised by hand."""
    package = Path(__file__).parent
    files = [*package.rglob("*.py"), package.parent / "retrieval" / "text.py"]
    code = b"".join(file.read_bytes().replace(b"\r\n", b"\n") for file in sorted(files))
    return hashlib.sha256(code).hexdigest()[:12]


class Pipeline:
    def __init__(self, writer: GraphWriter, embedder: Embedder, settings: Settings, gate: ModelGate) -> None:
        self._writer = writer
        self._embedder = embedder
        self._settings = settings
        self._gate = gate

    async def run(
        self, repo: Path, commit: str, *, snapshot: str, name: str, ref: str, report: StepReport | None = None
    ) -> SnapshotSummary:
        """Read ``commit`` from the repository's objects and replace ``snapshot`` in Neo4j with it.

        ``report`` gets the full list of steps each time one of them changes. When a step fails, nothing of the new
        snapshot stays in Neo4j. An older one of the same name is only touched once everything else has worked.
        """
        steps = _Steps(report)
        ir = SnapshotIR(id=snapshot, name=name, commit=commit, ref=ref)
        async with steps.run("discover") as step:
            found = await discover(await GitRepository.open(str(repo)), commit, self._settings)
            ir.skipped, ir.redacted = found.skipped, sum(file.redacted for file in found.files)
            left_out = {f"left_out_{reason}": number for reason, number in found.skipped.items()}
            step.counts = {"files": len(found.files), "secrets_masked": ir.redacted, **left_out}
            if not found.files:
                raise IngestFailed(f"There is nothing to index in commit {commit[:12]}.")
        async with steps.run("parse") as step:
            code = [file for file in found.files if file.language in CODE]

            async def parsed_so_far(files: int) -> None:
                step.counts = {"files": files}
                await steps.report()

            parsed = await parse_files(code, parsed_so_far)
            ir.symbols = [symbol for file in parsed for symbol in file.symbols]
            broken = sum(file.has_error for file in parsed)
            step.counts = {"files": len(code), "symbols": len(ir.symbols), "with_errors": broken}
        async with steps.run("resolve") as step:
            await asyncio.to_thread(_connect, ir, found, parsed)
            step.counts = {"calls_and_uses": ir.sites_total, "resolved": ir.sites_resolved}
        async with steps.run("chunk") as step:
            left = await asyncio.to_thread(_cut, ir, found.files, parsed, self._settings.max_chunks)
            step.counts = {"pieces": len(ir.chunks)} | ({"left_out_over_limit": left} if left else {})
            if not ir.chunks:
                raise IngestFailed(f"All files in commit {commit[:12]} are empty.")
        async with steps.run("embed") as step:
            vectors = await self._embed(ir.chunks, step, steps)
        try:
            async with steps.run("load") as step:
                step.counts = await write_snapshot(
                    self._writer,
                    ir,
                    vectors,
                    embedding_model=self._embedder.model,
                    embedding_digest=self._embedder.digest,
                )
            async with steps.run("verify") as step:
                stored = await finish_snapshot(self._writer, ir)
                step.counts = {"matching_counts": len(stored)}
        except BaseException:
            await asyncio.shield(delete_snapshot(self._writer, snapshot))
            raise
        return SnapshotSummary(
            id=snapshot,
            name=name,
            commit=commit,
            ref=ref,
            files=len(ir.files),
            symbols=len(ir.symbols),
            chunks=len(ir.chunks),
            edges={kind: number for kind, number in stored.items() if kind.isupper()},
            sites_total=ir.sites_total,
            sites_resolved=ir.sites_resolved,
            embedding_model=self._embedder.model,
            index_version=index_version(self._embedder),
            indexed_at=datetime.now(UTC),
        )

    async def _embed(self, chunks: Sequence[ChunkIR], step: IngestStep, steps: _Steps) -> list[Vector]:
        vectors: list[Vector] = []
        cached = shortened = 0
        for some in batched(chunks, _TEXTS_PER_TURN):
            async with self._gate.turn():
                result = await self._embedder.documents([piece.embed_text for piece in some])
            vectors += result.vectors
            cached += result.cached
            shortened += result.shortened
            step.counts = {"pieces": len(vectors), "known_before": cached}
            if shortened:
                step.counts["shortened"] = shortened
            await steps.report()
        return vectors


def _connect(ir: SnapshotIR, found: Discovery, parsed: Sequence[ParsedFile]) -> None:
    by_path = {file.path: file for file in parsed}
    for file in found.files:
        facts = by_path.get(file.path)
        lines = facts.loc if facts else len(split_lines(file.text))
        has_error = facts is not None and facts.has_error
        ir.files.append(FileIR(file.path, file.language, file.blob, lines, file.is_test, has_error))
    result = resolve(parsed, {file.path: file.text for file in found.files})
    ir.symbol_edges, ir.file_edges, ir.packages = result.symbol_edges, result.file_edges, result.packages
    ir.sites_total, ir.sites_resolved = result.sites_total, result.sites_resolved


def _cut(ir: SnapshotIR, files: Sequence[SourceFile], parsed: Sequence[ParsedFile], limit: int) -> int:
    """Returns how many pieces were left out. Data files go first when there are too many."""
    by_path = {file.path: file for file in parsed}
    left = 0
    for file in sorted(files, key=lambda file: (file.path not in by_path, file.path)):
        pieces = chunk(file, by_path.get(file.path))
        room = max(0, limit - len(ir.chunks))
        ir.chunks += pieces[:room]
        left += len(pieces[room:])
    ir.chunks.sort(key=lambda piece: (piece.file, piece.start_line, piece.end_line))
    return left


class _Steps:
    def __init__(self, report: StepReport | None) -> None:
        self._steps = {step.name: step for step in new_steps()}
        self._report = report

    async def report(self) -> None:
        if self._report is not None:
            await self._report([step.model_copy(deep=True) for step in self._steps.values()])

    @asynccontextmanager
    async def run(self, name: IngestStepName) -> AsyncIterator[IngestStep]:
        step, begin = self._steps[name], time.perf_counter()
        step.status = "running"
        await self.report()
        try:
            yield step
        except BaseException:
            step.status = "failed"
            raise
        else:
            step.status = "done"
        finally:
            step.ms = round((time.perf_counter() - begin) * 1000, 1)
            await self.report()
