"""Everything that can happen in a run, as one typed, ordered, replayable log.

The runner is the only writer. Each event gets the next sequence number of its run and is stored before it is
sent, so a client that reconnects with ``Last-Event-ID`` sees exactly the events it missed. The UI is a pure
reducer over this log: adding a type here breaks its exhaustive switch until the UI handles it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from blast_radius.models.domain import (
    ActorKind,
    Brief,
    Channel,
    CriticReport,
    Decision,
    Evidence,
    ImpactItem,
    Model,
    Plan,
    Provider,
    QueryRecord,
    RankedFile,
    Relation,
    RunKind,
    StepName,
    TicketTerm,
)


class _Event(Model):
    seq: int = Field(ge=1)
    run_id: str
    ts: datetime


class RunQueued(_Event):
    """The graphics card does one run at a time."""

    type: Literal["run.queued"] = "run.queued"
    ahead: int = Field(ge=0)


class RunStarted(_Event):
    type: Literal["run.started"] = "run.started"
    kind: RunKind
    snapshot: str
    title: str
    ticket: str
    provider: Provider
    model: str
    model_digest: str | None
    channels: list[Channel]


class RunResumed(_Event):
    """The run continues from its checkpoint, either after a decision or because the API restarted."""

    type: Literal["run.resumed"] = "run.resumed"
    reason: Literal["signoff", "restart"]
    step: StepName


class StepStarted(_Event):
    """Starts a step from nothing. After a restart the same step can start again; what it sent before is void."""

    type: Literal["step.started"] = "step.started"
    step: StepName
    revision: int
    attempt: int


class StepFinished(_Event):
    type: Literal["step.finished"] = "step.finished"
    step: StepName
    revision: int
    attempt: int
    ms: float
    summary: str


class EntryPointsFound(_Event):
    type: Literal["retrieval.entry_points"] = "retrieval.entry_points"
    files: list[RankedFile]
    terms: list[TicketTerm]


class RingFound(_Event):
    """Files at one distance from the entry points, in one direction."""

    type: Literal["retrieval.ring"] = "retrieval.ring"
    relation: Relation
    hops: int
    files: list[RankedFile]


class RetrievalReady(_Event):
    type: Literal["retrieval.ready"] = "retrieval.ready"
    corpus_files: int
    evidence: list[Evidence]
    tests: list[RankedFile]
    queries: list[QueryRecord]
    config_hash: str
    ms: float


class LlmStarted(_Event):
    type: Literal["llm.started"] = "llm.started"
    step: StepName


class LlmDelta(_Event):
    """A batch of model output. Batches keep the log small; they are not single tokens."""

    type: Literal["llm.delta"] = "llm.delta"
    step: StepName
    text: str


class LlmFinished(_Event):
    type: Literal["llm.finished"] = "llm.finished"
    step: StepName
    input_tokens: int
    output_tokens: int
    tokens_per_second: float | None
    ms: float


class AnalysisReady(_Event):
    type: Literal["analysis.ready"] = "analysis.ready"
    revision: int
    impacts: list[ImpactItem]


class PlanReady(_Event):
    type: Literal["plan.ready"] = "plan.ready"
    revision: int
    attempt: int
    plan: Plan


class CriticReported(_Event):
    type: Literal["critic.report"] = "critic.report"
    report: CriticReport


class BriefReady(_Event):
    type: Literal["brief.ready"] = "brief.ready"
    brief: Brief


class SignoffRequested(_Event):
    type: Literal["signoff.requested"] = "signoff.requested"
    interrupt_id: str
    brief_sha256: str
    revision: int


class SignoffDecided(_Event):
    type: Literal["signoff.decided"] = "signoff.decided"
    decision: Decision
    feedback: str
    actor_kind: ActorKind
    claimed_name: str
    revision: int
    audit_hash: str


class RunFinished(_Event):
    type: Literal["run.finished"] = "run.finished"
    outcome: Literal["approved", "closed"]
    ms: float


class RunFailed(_Event):
    type: Literal["run.failed"] = "run.failed"
    step: StepName | None
    error: str


class RunCancelled(_Event):
    type: Literal["run.cancelled"] = "run.cancelled"


RunEvent = Annotated[
    RunQueued
    | RunStarted
    | RunResumed
    | StepStarted
    | StepFinished
    | EntryPointsFound
    | RingFound
    | RetrievalReady
    | LlmStarted
    | LlmDelta
    | LlmFinished
    | AnalysisReady
    | PlanReady
    | CriticReported
    | BriefReady
    | SignoffRequested
    | SignoffDecided
    | RunFinished
    | RunFailed
    | RunCancelled,
    Field(discriminator="type"),
]

RUN_EVENT: TypeAdapter[RunEvent] = TypeAdapter(RunEvent)
"""Parses and serialises any event: ``RUN_EVENT.validate_json(row)``, ``RUN_EVENT.dump_json(event)``."""

TERMINAL_EVENTS = frozenset({"run.finished", "run.failed", "run.cancelled"})
