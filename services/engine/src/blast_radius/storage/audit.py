"""The append-only, hash-chained log of decisions.

It is tamper-evident, not tamper-proof: whoever can write the SQLite file can rewrite the whole chain. A production
deployment would anchor the newest hash somewhere else and put real authentication in front.
"""

from __future__ import annotations

import getpass

from pydantic import ValidationError

from blast_radius.canonical import sha256_of
from blast_radius.models.domain import ActorKind, AuditCheck, AuditEntry, AuditEvent, Brief, RunKind
from blast_radius.storage.db import Database, Executor, Transaction
from blast_radius.storage.runs import RunRecord, now

GENESIS = "0" * 64

_KIND_BY_ACTOR: dict[ActorKind, RunKind] = {
    "human": "interactive",
    "cli": "cli",
    "autopilot": "demo",
    "eval": "eval",
    "a2a": "a2a",
}


def run_kind(actor: ActorKind) -> RunKind:
    """How a run is labelled follows from who started it, and the server works that out (see ``api/caller.py``)."""
    return _KIND_BY_ACTOR[actor]


def _os_user() -> str:
    try:
        return getpass.getuser()
    except (OSError, KeyError, ImportError):
        return "unknown"


class AuditLog:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def append(
        self,
        tx: Transaction,
        *,
        run: RunRecord,
        event: AuditEvent,
        actor_kind: ActorKind,
        claimed_name: str = "",
        feedback: str = "",
        acknowledged_unresolved: bool = False,
        brief: Brief | None = None,
    ) -> AuditEntry:
        """Add a row inside ``tx``, so the log and the state change it describes are saved together or not at all."""
        last = await tx.fetch_one("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1")
        provenance = brief.provenance if brief else None
        draft = AuditEntry(
            seq=int(last["seq"]) + 1 if last else 1,
            ts=now(),
            run_id=run.id,
            event=event,
            actor_kind=actor_kind,
            os_user=_os_user(),
            claimed_name=claimed_name,
            feedback=feedback,
            brief_sha256=brief.sha256 if brief else None,
            revision=run.revision,
            snapshot=run.snapshot,
            model=run.model,
            model_digest=provenance.model_digest if provenance else None,
            prompt_version=provenance.prompt_version if provenance else "",
            retrieval_config=provenance.retrieval_config if provenance else "",
            check_status=brief.check_status if brief else None,
            acknowledged_unresolved=acknowledged_unresolved,
            prev_hash=last["hash"] if last else GENESIS,
            hash=GENESIS,
        )
        entry = draft.model_copy(update={"hash": sha256_of(draft, exclude={"hash"})})
        await tx.execute(
            "INSERT INTO audit (seq, run_id, entry, hash) VALUES (?, ?, ?, ?)",
            (entry.seq, entry.run_id, entry.model_dump_json(), entry.hash),
        )
        return entry

    async def entries(self, *, run_id: str | None = None, limit: int = 200) -> list[AuditEntry]:
        """Newest first."""
        where, params = ("WHERE run_id = ?", (run_id,)) if run_id else ("", ())
        rows = await self._db.fetch_all(f"SELECT entry FROM audit {where} ORDER BY seq DESC LIMIT ?", (*params, limit))
        return [AuditEntry.model_validate_json(row["entry"]) for row in rows]

    async def verify(self, *, on: Executor | None = None) -> AuditCheck:
        """Walk the chain from the first row and report where it stops matching."""
        rows = await (on or self._db).fetch_all("SELECT seq, run_id, entry, hash FROM audit ORDER BY seq")
        previous = GENESIS
        for position, row in enumerate(rows, start=1):
            try:
                entry = AuditEntry.model_validate_json(row["entry"])
            except ValidationError:
                return AuditCheck(intact=False, rows=len(rows), head=previous, broken_at=position)
            intact = (
                entry.seq == row["seq"] == position
                and entry.run_id == row["run_id"]
                and entry.hash == row["hash"]
                and entry.prev_hash == previous
                and sha256_of(entry, exclude={"hash"}) == entry.hash
            )
            if not intact:
                return AuditCheck(intact=False, rows=len(rows), head=previous, broken_at=position)
            previous = entry.hash
        return AuditCheck(intact=True, rows=len(rows), head=previous)
