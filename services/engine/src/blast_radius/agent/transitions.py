"""Every change of a run's status.

Each one is a single transaction: the status, the event that announces it, and a row in the audit log if somebody has
decided something. Nobody can see one without the others, and a process that dies leaves all of it or nothing.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from uuid import uuid4

from blast_radius.agent.llm import ChatModel
from blast_radius.agent.nodes import outcome_of
from blast_radius.agent.state import Outcome
from blast_radius.errors import Conflict, Invalid, StaleSignoff
from blast_radius.gate import ModelGate
from blast_radius.models.api import CreateRunRequest, SignoffRequest
from blast_radius.models.domain import ActorKind, AuditEntry, Brief, PendingSignoff, RunStatus, StepName
from blast_radius.models.events import (
    BriefReady,
    RunCancelled,
    RunFailed,
    RunFinished,
    RunQueued,
    RunResumed,
    RunStarted,
    SignoffDecided,
    SignoffRequested,
    StepFinished,
    StepStarted,
)
from blast_radius.storage.audit import AuditLog, run_kind
from blast_radius.storage.db import Database, Transaction
from blast_radius.storage.runs import RecordedDecision, RunRecord, RunStore, now

ENDED: frozenset[RunStatus] = frozenset({"approved", "closed", "failed", "cancelled"})

_MAX_TITLE = 100


class Transitions:
    def __init__(self, db: Database, runs: RunStore, audit: AuditLog, gate: ModelGate) -> None:
        self._db = db
        self._runs = runs
        self._audit = audit
        self._gate = gate

    # -- before and during the work -----------------------------------------------------------------------------------

    async def create(self, request: CreateRunRequest, *, actor: ActorKind, chat: ChatModel) -> RunRecord:
        async with self._db.transaction() as tx:
            run = await self._runs.create(
                run_id=uuid4().hex,
                kind=run_kind(actor),
                snapshot=request.snapshot,
                title=title_of(request.ticket),
                ticket=request.ticket,
                channels=request.channels,
                inject_fault=request.inject_fault,
                provider=chat.provider,
                model=chat.name,
                on=tx,
            )
            await self._audit.append(tx, run=run, event="run.created", actor_kind=actor)
            await self._line_up(tx, run.id)
        return run

    async def queue(self, run_id: str) -> None:
        """For a run that an earlier process has left behind. The others are put into the queue as they come in."""
        async with self._db.transaction() as tx:
            await self._line_up(tx, run_id)

    async def _line_up(self, tx: Transaction, run_id: str) -> None:
        ahead = self._gate.ahead
        if ahead:
            await self._runs.update(run_id, status="queued", on=tx)
            await self._runs.append(RunQueued, run_id, on=tx, ahead=ahead)

    async def start(self, run: RunRecord, *, model_digest: str | None) -> None:
        async with self._db.transaction() as tx:
            await self._runs.update(run.id, status="running", on=tx)
            await self._runs.append(
                RunStarted,
                run.id,
                on=tx,
                kind=run.kind,
                snapshot=run.snapshot,
                title=run.title,
                ticket=run.ticket,
                provider=run.provider,
                model=run.model,
                model_digest=model_digest,
                channels=run.channels,
            )

    async def resume(self, run: RunRecord, *, reason: Literal["signoff", "restart"], step: StepName) -> None:
        resumes = run.auto_resumes + 1 if reason == "restart" else run.auto_resumes
        async with self._db.transaction() as tx:
            await self._runs.update(run.id, status="running", auto_resumes=resumes, on=tx)
            await self._runs.append(RunResumed, run.id, on=tx, reason=reason, step=step)

    # -- the decision -------------------------------------------------------------------------------------------------

    async def ask(self, run_id: str, brief: Brief, interrupt_id: str) -> None:
        """The graph has stopped with a brief that needs a decision."""
        asked = {"interrupt_id": interrupt_id, "brief_sha256": brief.sha256, "revision": brief.revision}
        async with self._db.transaction() as tx:
            await self._runs.update(
                run_id,
                status="awaiting_signoff",
                revision=brief.revision,
                brief=brief,
                pending=PendingSignoff.model_validate({**asked, "requested_at": now()}),
                auto_resumes=0,
                on=tx,
            )
            await self._runs.append(StepStarted, run_id, on=tx, step="signoff", revision=brief.revision, attempt=1)
            await self._runs.append(BriefReady, run_id, on=tx, brief=brief)
            await self._runs.append(SignoffRequested, run_id, on=tx, **asked)

    async def ask_again(self, run_id: str) -> None:
        """The process has been restarted, and the brief is still waiting."""
        async with self._db.transaction() as tx:
            await self._runs.append(RunResumed, run_id, on=tx, reason="restart", step="signoff")

    async def decide(
        self, run_id: str, request: SignoffRequest, *, actor: ActorKind
    ) -> tuple[AuditEntry, RunRecord | None]:
        """Returns the row in the audit log, and the run if it can go on now. If the same decision came before, for
        example because somebody has clicked twice, the answer is the first row, and nothing else happens."""
        async with self._db.transaction() as tx:
            run = await self._runs.record(run_id, on=tx)
            decision = _read(request, run.brief)
            if decision == run.decision:
                first = await self._last_decision(run_id)
                if first.brief_sha256 == request.brief_sha256:
                    return first, None
            waiting = run.pending
            if (
                run.brief is None
                or waiting is None
                or (waiting.interrupt_id, waiting.brief_sha256) != (request.interrupt_id, request.brief_sha256)
            ):
                raise StaleSignoff("This brief is not waiting for a decision any more. Reload the page to see why.")
            _refuse_if_not_allowed(decision, run.brief, actor)

            is_approved = decision.decision == "approve"
            entry = await self._audit.append(
                tx,
                run=run,
                event="signoff.approve" if is_approved else "signoff.bounce",
                actor_kind=actor,
                claimed_name=request.reviewer.strip(),
                feedback=decision.feedback,
                acknowledged_unresolved=decision.acknowledged_unresolved,
                brief=run.brief,
            )
            await self._runs.update(run_id, status="running", pending=None, decision=decision, on=tx)
            await self._runs.append(
                SignoffDecided,
                run_id,
                on=tx,
                decision=decision.decision,
                feedback=decision.feedback,
                actor_kind=actor,
                claimed_name=entry.claimed_name,
                revision=waiting.revision,
                audit_hash=entry.hash,
            )
            await self._runs.append(
                StepFinished,
                run_id,
                on=tx,
                step="signoff",
                revision=waiting.revision,
                attempt=1,
                ms=_ms_since(waiting.requested_at),
                summary="Approved" if is_approved else "Sent back",
            )
            if outcome_of(decision.decision, waiting.revision) is None:
                await self._line_up(tx, run_id)
            return entry, await self._runs.record(run_id, on=tx)

    async def _last_decision(self, run_id: str) -> AuditEntry:
        rows = await self._audit.entries(run_id=run_id)
        return next(row for row in rows if row.event in ("signoff.approve", "signoff.bounce"))

    # -- the end ------------------------------------------------------------------------------------------------------

    async def finish(self, run_id: str, outcome: Outcome) -> None:
        async with self._db.transaction() as tx:
            run = await self._runs.record(run_id, on=tx)
            await self._runs.update(run_id, status=outcome, on=tx)
            await self._runs.append(RunFinished, run_id, on=tx, outcome=outcome, ms=_ms_since(run.created_at))
            await self._audit.append(
                tx,
                run=run,
                event="run.approved" if outcome == "approved" else "run.closed",
                actor_kind="system",
                brief=run.brief,
            )

    async def fail(self, run_id: str, error: str) -> None:
        step = await self.last_step(run_id)
        async with self._db.transaction() as tx:
            run = await self._runs.record(run_id, on=tx)
            await self._runs.update(run_id, status="failed", pending=None, error=error, on=tx)
            await self._runs.append(RunFailed, run_id, on=tx, step=step, error=error)
            await self._audit.append(tx, run=run, event="run.failed", actor_kind="system")

    async def last_step(self, run_id: str) -> StepName | None:
        """The one that has started last, according to the event log."""
        events = await self._runs.events(run_id)
        return next((event.step for event in reversed(events) if isinstance(event, StepStarted)), None)

    async def ask_to_cancel(self, run_id: str, *, actor: ActorKind) -> None:
        """The first half of cancelling. From here on nothing else can become of the run, not even after a crash."""
        async with self._db.transaction() as tx:
            run = await self._runs.record(run_id, on=tx)
            if run.status in ENDED:
                raise Conflict("This run has already ended.")
            if not run.cancel_asked:
                await self._runs.update(run_id, cancel_asked=True, pending=None, on=tx)
                await self._audit.append(tx, run=run, event="run.cancelled", actor_kind=actor)

    async def cancel(self, run_id: str) -> RunRecord:
        """The second half, when nobody works on the run any more."""
        async with self._db.transaction() as tx:
            if (await self._runs.record(run_id, on=tx)).status != "cancelled":
                await self._runs.update(run_id, status="cancelled", on=tx)
                await self._runs.append(RunCancelled, run_id, on=tx)
            return await self._runs.record(run_id, on=tx)

    async def delete(self, run_id: str, *, actor: ActorKind) -> None:
        async with self._db.transaction() as tx:
            run = await self._runs.record(run_id, on=tx)
            await self._audit.append(tx, run=run, event="run.purged", actor_kind=actor)
            await self._runs.delete(run_id, on=tx)
        await self._db.forget_deleted()


def title_of(ticket: str) -> str:
    """The first line with something in it, without the signs of a heading. If it is long, its first sentence."""
    lines = (line.strip("#*_=- \t") for line in ticket.splitlines())
    title = next(filter(None, lines), ticket)
    if len(title) > _MAX_TITLE:
        title = re.split(r"(?<=[.!?])\s", title, maxsplit=1)[0]
    if len(title) <= _MAX_TITLE:
        return title
    start = title[:_MAX_TITLE]
    return f"{start.rpartition(' ')[0] or start}…"


def _read(request: SignoffRequest, brief: Brief | None) -> RecordedDecision:
    is_needed = request.decision == "approve" and brief is not None and brief.check_status == "unresolved"
    return RecordedDecision(
        interrupt_id=request.interrupt_id,
        decision=request.decision,
        feedback=request.feedback.strip(),
        acknowledged_unresolved=is_needed and request.acknowledge_unresolved,
    )


def _refuse_if_not_allowed(decision: RecordedDecision, brief: Brief, actor: ActorKind) -> None:
    if decision.decision == "bounce":
        if not decision.feedback:
            raise Invalid(
                "Say what is wrong or missing. The next plan can only be better if it takes that into account."
            )
        return
    if brief.check_status == "unresolved":
        if actor == "autopilot":
            raise Conflict("The check still objects to this brief. An autopilot may not approve it, only a person may.")
        if not decision.acknowledged_unresolved:
            raise Conflict(
                "The check still objects to this brief. To approve it all the same, confirm that you have read the "
                "objections (`--accept-unresolved` on the command line)."
            )


def _ms_since(moment: datetime) -> float:
    return (now() - moment).total_seconds() * 1000
