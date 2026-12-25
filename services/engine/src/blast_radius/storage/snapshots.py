"""Which commits are indexed, and how each ingest went."""

from __future__ import annotations

from pathlib import Path

from blast_radius.errors import NotFound
from blast_radius.models.domain import IngestRun, SnapshotSummary
from blast_radius.storage.db import Database


class SnapshotStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def save(self, summary: SnapshotSummary, root_path: Path) -> None:
        await self._db.execute(
            "INSERT INTO snapshots (id, root_path, summary, indexed_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET root_path = excluded.root_path, summary = excluded.summary,"
            " indexed_at = excluded.indexed_at",
            (summary.id, str(root_path), summary.model_dump_json(), summary.indexed_at.isoformat()),
        )

    async def all(self) -> list[SnapshotSummary]:
        rows = await self._db.fetch_all("SELECT summary FROM snapshots ORDER BY indexed_at DESC, id")
        return [SnapshotSummary.model_validate_json(row["summary"]) for row in rows]

    async def find(self, snapshot: str) -> SnapshotSummary | None:
        row = await self._db.fetch_one("SELECT summary FROM snapshots WHERE id = ?", (snapshot,))
        return SnapshotSummary.model_validate_json(row["summary"]) if row else None

    async def get(self, snapshot: str) -> SnapshotSummary:
        found = await self.find(snapshot)
        if found is None:
            raise NotFound(f"{snapshot} is not indexed.")
        return found

    async def root_path(self, snapshot: str) -> Path:
        """Folder of the repository. Local detail: never send it to a client or write it to a published file."""
        row = await self._db.fetch_one("SELECT root_path FROM snapshots WHERE id = ?", (snapshot,))
        if row is None:
            raise NotFound(f"{snapshot} is not indexed.")
        return Path(row["root_path"])

    async def delete(self, snapshot: str) -> None:
        await self._db.execute("DELETE FROM snapshots WHERE id = ?", (snapshot,))

    async def save_ingest(self, run: IngestRun) -> None:
        await self._db.execute(
            "INSERT INTO ingest_runs (id, snapshot, record, started_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET record = excluded.record",
            (run.id, run.snapshot, run.model_dump_json(), run.started_at.isoformat()),
        )

    async def ingest(self, ingest_id: str) -> IngestRun:
        row = await self._db.fetch_one("SELECT record FROM ingest_runs WHERE id = ?", (ingest_id,))
        if row is None:
            raise NotFound(f"There is no ingest {ingest_id}.")
        return IngestRun.model_validate_json(row["record"])

    async def unfinished_ingests(self) -> list[IngestRun]:
        rows = await self._db.fetch_all(
            "SELECT record FROM ingest_runs WHERE json_extract(record, '$.status') IN ('pending', 'running')"
        )
        return [IngestRun.model_validate_json(row["record"]) for row in rows]

    async def latest_ingest(self, snapshot: str | None = None) -> IngestRun | None:
        where, params = ("WHERE snapshot = ?", (snapshot,)) if snapshot else ("", ())
        row = await self._db.fetch_one(
            f"SELECT record FROM ingest_runs {where} ORDER BY started_at DESC, id LIMIT 1", params
        )
        return IngestRun.model_validate_json(row["record"]) if row else None
