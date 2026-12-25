"""Request and response bodies that exist only at the HTTP boundary."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from blast_radius.models.domain import AuditEntry, Channel, Decision, Model, Provider, Sha256, StepName

MAX_TICKET_CHARS = 20_000

Ticket = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=MAX_TICKET_CHARS)]


def all_channels() -> list[Channel]:
    return ["lexical", "vector", "graph"]


class Problem(Model):
    """Body of every error response."""

    error: str = Field(description="Stable code, for example `stale_signoff`.")
    message: str = Field(description="One sentence that says what happened and what to do next.")


class Health(Model):
    status: Literal["ok"] = "ok"
    pid: int


class ComponentStatus(Model):
    name: Literal["api", "neo4j", "ollama", "chat_model", "embedding_model", "demo_index"]
    state: Literal["starting", "ready", "down"]
    detail: str = ""


class SystemStatus(Model):
    ready: bool
    components: list[ComponentStatus]
    provider: Provider
    model: str
    model_digest: str | None
    versions: dict[str, str]
    offline_guard: bool = Field(description="True when the process refuses every connection that is not loopback.")
    demo: bool = Field(description="True when this instance was started by the demo command.")
    demo_snapshot: str | None = Field(description="The indexed demo repository, once there is one.")
    pid: int = Field(description="Process id of the API; it changes when the demo restarts it.")
    started_at: str


class RegisterRepoRequest(Model):
    path: str = Field(min_length=1, max_length=1024, description="Absolute path of a local git repository.")
    ref: str = Field(default="HEAD", min_length=1, max_length=256)


class FolderChoice(Model):
    path: str | None = Field(description="Null when the window was closed without a choice.")


class RetrieveRequest(Model):
    snapshot: str
    ticket: Ticket
    channels: list[Channel] = Field(default_factory=all_channels, min_length=1)


class CreateRunRequest(Model):
    snapshot: str
    ticket: Ticket
    channels: list[Channel] = Field(default_factory=all_channels, min_length=1)
    inject_fault: bool = Field(
        default=False,
        description="Plant the name of a file that does not exist in the first plan, to show the check working. "
        "It is labelled as planted in every event, the brief and the trace.",
    )


class SignoffRequest(Model):
    """A decision is bound to one interrupt and one exact brief, so a stale tab cannot approve something unread."""

    decision: Decision
    feedback: str = Field(default="", max_length=2_000)
    interrupt_id: str
    brief_sha256: Sha256
    acknowledge_unresolved: bool = Field(
        default=False, description="Required to approve a brief whose check gave up. Recorded in the audit log."
    )
    reviewer: str = Field(default="", max_length=80, description="Shown in the audit log as an unverified name.")


class SignoffResponse(Model):
    decision: Decision
    audit: AuditEntry


class AgentNode(Model):
    id: StepName
    label: str


class AgentEdge(Model):
    source: str
    target: str
    conditional: bool


class AgentGraph(Model):
    """The compiled LangGraph, as LangGraph itself describes it. The UI draws its step rail from this."""

    nodes: list[AgentNode]
    edges: list[AgentEdge]


class Neighbour(Model):
    file: str
    symbol: str | None
    kind: str
    line: int
    via: str
    direction: Literal["dependent", "dependency"]


class SourceSlice(Model):
    file: str
    start_line: int
    end_line: int
    language: str
    text: str


class DemoTicket(Model):
    id: str
    title: str
    reporter: str
    plain: str = Field(description="In the words of the person who has the problem. No file or code names.")
    developer: str = Field(description="The same request as an engineer on that team would write it.")


class DemoUpdate(Model):
    """Sent by the demo runner on every beat, and again after it has restarted the API."""

    beat: str
    caption: str
    run_id: str | None = None
    show: Literal["run", "evals"] = Field(default="run", description="Screen the page should be on.")
    finished: bool = False


class DemoState(Model):
    """What the demo runner is doing. The page only shows it; the runner acts through the same API as everyone else."""

    active: bool = Field(description="The autopilot is driving. False before it starts, after it ends or gives up.")
    beat: str = ""
    caption: str = ""
    run_id: str | None = None
    show: Literal["run", "evals"] = "run"
    taken_over: bool = Field(
        default=False, description="A person pressed a key. The autopilot does nothing after that."
    )


class Confirm(Model):
    """Empty body of requests that need no data. A body has to be there, so that a plain web form cannot send them."""
