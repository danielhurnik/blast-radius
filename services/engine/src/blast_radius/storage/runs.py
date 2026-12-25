"""Runs and their event log."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import aiosqlite

from blast_radius.errors import NotFound
from blast_radius.models.domain import (
    Brief,
    Channel,
    Decision,
    Model,
    PendingSignoff,
    Provider,
    RunDetail,
    RunKind,
    RunStatus,
    RunSummary,
)
from blast_radius.models.events import RUN_EVENT, RunEvent
from blast_radius.storage.db import Database, Executor


def now() -> datetime:
    return datetime.now(UTC)


class RecordedDecision(Model):
    """The accepted answer to one interrupt.

    It is stored in the same transaction as the audit row, before the agent is resumed. If the API dies in between,
    recovery can hand the decision to the agent without asking the reviewer again.
    """

    interrupt_id: str
    decision: Decision
    feedback: str
    acknowledged_unresolved: bool = False


@dataclass(frozen=True, slots=True)
class RunRecord:
    """A row of ``runs`` as the runner needs it."""

    id: str
    kind: RunKind
    snapshot: str
    title: str
    ticket: str
    channels: list[Channel]
    inject_fault: bool
    status: RunStatus
    cancel_asked: bool
    """Someone cancelled the run. In the checkpoint it looks the same as a crash, so recovery has to know."""
    auto_resumes: int
    """How often the run was picked up again after the API died. Limited, or a crashing step would loop forever."""
    revision: int
    provider: Provider
    model: str
    pending: PendingSignoff | None
    decision: RecordedDecision | None
    brief: Brief | None
    error: str | None
    created_at: datetime
    updated_at: datetime

    def summary(self) -> RunSummary:
        return RunSummary(
            id=self.id,
            kind=self.kind,
            snapshot=self.snapshot,
            title=self.title,
            status=self.status,
            revision=self.revision,
            provider=self.provider,
            model=self.model,
            created_at=self.created_at,
            updated_at=self.updated_at,
            error=self.error,
        )


def _record(row: aiosqlite.Row) -> RunRecord:
    return RunRecord(
        id=row["id"],
        kind=row["kind"],
        snapshot=row["snapshot"],
        title=row["title"],
        ticket=row["ticket"],
        channels=json.loads(row["channels"]),
        inject_fault=bool(row["inject_fault"]),
        status=row["status"],
        cancel_asked=bool(row["cancel_asked"]),
        auto_resumes=row["auto_resumes"],
        revision=row["revision"],
        provider=row["provider"],
        model=row["model"],
        pending=PendingSignoff.model_validate_json(row["pending"]) if row["pending"] else None,
        decision=RecordedDecision.model_validate_json(row["decision"]) if row["decision"] else None,
        brief=Brief.model_validate_json(row["brief"]) if row["brief"] else None,
        error=row["error"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


_WITH_LAST_SEQ = (
    "SELECT runs.*, (SELECT COALESCE(MAX(seq), 0) FROM run_events WHERE run_id = runs.id) AS last_seq FROM runs"
)
"""One statement on purpose: whoever follows the run from ``last_seq`` must not miss what belongs to its status."""


def _detail(row: aiosqlite.Row) -> RunDetail:
    record = _record(row)
    return RunDetail(
        **record.summary().model_dump(),
        ticket=record.ticket,
        pending=record.pending,
        brief=record.brief,
        last_seq=row["last_seq"],
    )


_UNSET: Any = object()


class RunStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(
        self,
        *,
        run_id: str,
        kind: RunKind,
        snapshot: str,
        title: str,
        ticket: str,
        channels: Sequence[Channel],
        inject_fault: bool,
        provider: Provider,
        model: str,
        on: Executor | None = None,
    ) -> RunRecord:
        stamp = now().isoformat()
        await (on or self._db).execute(
            "INSERT INTO runs (id, kind, snapshot, title, ticket, channels, inject_fault, status, provider, model,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?)",
            (
                run_id,
                kind,
                snapshot,
                title,
                ticket,
                json.dumps(list(channels)),
                int(inject_fault),
                provider,
                model,
                stamp,
                stamp,
            ),
        )
        return await self.record(run_id, on=on)

    async def record(self, run_id: str, *, on: Executor | None = None) -> RunRecord:
        row = await (on or self._db).fetch_one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if row is None:
            raise NotFound(f"There is no run {run_id}.")
        return _record(row)

    async def detail(self, run_id: str) -> RunDetail:
        row = await self._db.fetch_one(f"{_WITH_LAST_SEQ} WHERE id = ?", (run_id,))
        if row is None:
            raise NotFound(f"There is no run {run_id}.")
        return _detail(row)

    async def of_kind(self, kind: RunKind) -> list[RunDetail]:
        rows = await self._db.fetch_all(f"{_WITH_LAST_SEQ} WHERE kind = ? ORDER BY created_at DESC, id", (kind,))
        return [_detail(row) for row in rows]

    async def recent(self, limit: int = 50) -> list[RunSummary]:
        rows = await self._db.fetch_all("SELECT * FROM runs ORDER BY created_at DESC, id LIMIT ?", (limit,))
        return [_record(row).summary() for row in rows]

    async def with_status(self, *statuses: RunStatus) -> list[RunRecord]:
        marks = ", ".join("?" for _ in statuses)
        rows = await self._db.fetch_all(f"SELECT * FROM runs WHERE status IN ({marks}) ORDER BY created_at", statuses)
        return [_record(row) for row in rows]

    async def update(
        self,
        run_id: str,
        *,
        status: RunStatus = _UNSET,
        cancel_asked: bool = _UNSET,
        auto_resumes: int = _UNSET,
        revision: int = _UNSET,
        pending: PendingSignoff | None = _UNSET,
        decision: RecordedDecision | None = _UNSET,
        brief: Brief | None = _UNSET,
        error: str | None = _UNSET,
        on: Executor | None = None,
    ) -> None:
        """Change only the columns that are passed; ``None`` clears a nullable one."""
        changes: dict[str, object] = {
            name: value.model_dump_json() if isinstance(value, Model) else value
            for name, value in (
                ("status", status),
                ("cancel_asked", cancel_asked),
                ("auto_resumes", auto_resumes),
                ("revision", revision),
                ("pending", pending),
                ("decision", decision),
                ("brief", brief),
                ("error", error),
            )
            if value is not _UNSET
        }
        changes["updated_at"] = now().isoformat()
        assignments = ", ".join(f"{name} = ?" for name in changes)
        changed = await (on or self._db).execute(
            f"UPDATE runs SET {assignments} WHERE id = ?", (*changes.values(), run_id)
        )
        if changed != 1:
            raise NotFound(f"There is no run {run_id}.")

    async def append[E: Model](self, event: type[E], run_id: str, *, on: Executor | None = None, **fields: Any) -> E:
        """Store the next event of a run and return it with its sequence number.

        There is one writer per run (the runner), so reading the last number and inserting the next one cannot race.
        """
        target = on or self._db
        row = await target.fetch_one("SELECT COALESCE(MAX(seq), 0) + 1 FROM run_events WHERE run_id = ?", (run_id,))
        seq = int(row[0]) if row else 1
        made = event.model_validate({"seq": seq, "run_id": run_id, "ts": now(), **fields})
        payload = made.model_dump(mode="json")
        await target.execute(
            "INSERT INTO run_events (run_id, seq, type, event) VALUES (?, ?, ?, ?)",
            (run_id, seq, payload["type"], json.dumps(payload, ensure_ascii=False)),
        )
        return made

    async def events(self, run_id: str, *, after: int = 0) -> list[RunEvent]:
        rows = await self._db.fetch_all(
            "SELECT event FROM run_events WHERE run_id = ? AND seq > ? ORDER BY seq", (run_id, after)
        )
        return [RUN_EVENT.validate_json(row["event"]) for row in rows]

    async def delete(self, run_id: str, *, on: Executor | None = None) -> None:
        await (on or self._db).execute("DELETE FROM runs WHERE id = ?", (run_id,))
