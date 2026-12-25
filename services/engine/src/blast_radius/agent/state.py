"""What the agent remembers during a run, in the form in which LangGraph saves it after every step.

It is plain JSON and nothing else. A run can wait for its reviewer for days, and what was saved before an update of
this program has to be readable after it. The steps turn it into models with :func:`load` and back with :func:`dump`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal, TypedDict

from blast_radius.models.domain import Channel, Model
from blast_radius.storage.runs import RunRecord

JsonObject = dict[str, Any]
Outcome = Literal["approved", "closed"]


class AgentState(TypedDict, total=False):
    # The request
    run_id: str
    snapshot: str
    title: str
    ticket: str
    channels: list[Channel]
    inject_fault: bool

    # retrieve
    commit: str
    embedding_model: str
    embedding_digest: str
    retrieval_config: str
    evidence: list[JsonObject]
    """``Evidence``. After the analysis it holds only what the model was shown."""

    # analyse
    impacts: list[JsonObject]
    """``ImpactItem``, one for each piece of evidence."""

    # plan and critic
    revision: int
    """1, and one more after each bounce."""
    attempt: int
    """1 for the first plan of a revision, and one more each time the checker sends it back."""
    plan: JsonObject
    report: JsonObject
    """``CriticReport`` on the latest plan."""
    brief: JsonObject

    # signoff
    feedback: list[str]
    """What the reviewer wrote, one entry per bounce."""
    outcome: Outcome

    usage: JsonObject
    """``Usage``."""


class Usage(Model):
    """What the model has done so far, over all calls of the run."""

    model_digest: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    generate_ms: float = 0.0
    """Only the writing."""
    ms: float = 0.0
    """From the question to the end of the answer."""

    @property
    def tokens_per_second(self) -> float | None:
        return self.output_tokens / (self.generate_ms / 1000) if self.generate_ms else None


def first_state(run: RunRecord) -> AgentState:
    return AgentState(
        run_id=run.id,
        snapshot=run.snapshot,
        title=run.title,
        ticket=run.ticket,
        channels=run.channels,
        inject_fault=run.inject_fault,
        revision=1,
        attempt=1,
        feedback=[],
        usage=Usage().model_dump(),
    )


def load[M: Model](model: type[M], items: Iterable[Mapping[str, Any]]) -> list[M]:
    return [model.model_validate(item) for item in items]


def dump(items: Iterable[Model]) -> list[JsonObject]:
    return [item.model_dump(mode="json") for item in items]
