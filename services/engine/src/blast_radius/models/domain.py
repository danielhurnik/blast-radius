"""The vocabulary of Blast Radius: what is retrieved, judged, planned, checked and signed.

These models are the contract between ingest, retrieval, the agent, the API and the UI. The TypeScript types are
generated from them, so a change here changes both sides or breaks the build.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class Model(BaseModel):
    """Base for every contract type: unknown fields are errors, and defaults count as always present in output."""

    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


# ---------------------------------------------------------------------------------------------------------------------
# Code and snapshots
# ---------------------------------------------------------------------------------------------------------------------

SymbolKind = Literal[
    "module", "function", "method", "class", "interface", "type", "enum", "component", "hook", "constant"
]
"""Every code file has one ``module`` symbol, so calls made at the top level have a source."""

EdgeKind = Literal["CALLS", "REFERENCES", "IMPORTS", "HAS_MEMBER"]

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class SnapshotSummary(Model):
    """One repository at one commit, indexed. ``id`` is ``<name>@<first 12 characters of the commit>``."""

    id: str
    name: str
    commit: str
    ref: str
    files: int
    symbols: int
    chunks: int
    edges: dict[str, int] = Field(description="Number of relationships by type.")
    sites_total: int = Field(description="Call and reference sites the parser saw.")
    sites_resolved: int = Field(description="Sites that could be tied to a symbol in this repository.")
    embedding_model: str
    index_version: str = Field(description="Changes when parser, chunker or embedding model change; then re-index.")
    indexed_at: datetime
    is_demo: bool = False


IngestStepName = Literal["discover", "parse", "resolve", "chunk", "embed", "load", "verify"]
IngestStatus = Literal["pending", "running", "done", "failed"]


class IngestStep(Model):
    name: IngestStepName
    status: IngestStatus = "pending"
    ms: float | None = None
    counts: dict[str, int] = Field(default_factory=dict, description="What the step produced, skipped or redacted.")
    detail: str = ""


class IngestRun(Model):
    """One pass of the ingest pipeline. It is a fixed sequence of steps, not an agent."""

    id: str
    snapshot: str
    name: str
    commit: str
    ref: str
    status: IngestStatus
    steps: list[IngestStep]
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None


# ---------------------------------------------------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------------------------------------------------

Channel = Literal["lexical", "vector", "graph"]
"""How a file was found: BM25 text match, embedding similarity, or by following the code graph from the other two."""

Relation = Literal["entry", "dependent", "dependency"]
"""``entry``: matched the ticket. ``dependent``: uses an entry point. ``dependency``: is used by an entry point."""


class PathStep(Model):
    """One node on the chain that links an entry point to an affected file."""

    file: str
    symbol: str | None = Field(description="Qualified name, or null for a file-level step.")
    kind: SymbolKind | Literal["file"]
    line: int
    via: EdgeKind | None = Field(description="Relationship followed to get here; null for the first step.")


class RankedFile(Model):
    rank: int
    file: str
    language: str
    is_test: bool
    score: float
    seed_score: float = Field(description="Share of the score that comes from text search.")
    graph_score: float = Field(description="Share of the score that comes from following the graph.")
    relation: Relation
    hops: int = Field(ge=0, description="Distance from the nearest entry point; 0 for an entry point.")
    found_by: list[Channel]
    symbols: list[str] = Field(description="Qualified names that matched or were reached, best first.")
    path: list[PathStep] = Field(
        description="Shortest chain from an entry point, the strongest one if several are equally short. "
        "Empty for an entry point."
    )


EvidenceId = Annotated[str, Field(pattern=r"^E\d{2}$")]


class Evidence(Model):
    """A numbered piece of code. The model may only cite these ids, never free-form locations."""

    id: EvidenceId
    file: str
    symbol: str | None
    kind: SymbolKind | Literal["file"]
    start_line: int
    end_line: int
    relation: Relation
    hops: int
    found_by: list[Channel]
    rank: int = Field(description="Rank of the file this evidence comes from.")
    path: list[PathStep]
    snippet: str


class TicketTerm(Model):
    """A piece of the ticket that text search used, with its position, so the UI can underline it."""

    text: str
    start: int
    end: int
    kind: Literal["identifier", "path", "word"]
    hits: int = Field(description="Files in the candidate list that contain it.")


class QueryRecord(Model):
    """A Cypher query that ran, as shown in the UI. Vectors are shortened; everything else is verbatim."""

    name: str
    purpose: str
    cypher: str
    params: dict[str, JsonValue]
    rows: int
    ms: float


class RetrievalResult(Model):
    snapshot: str
    channels: list[Channel]
    config_hash: str = Field(description="Hash of the retrieval parameters; the same hash is printed with every eval.")
    corpus_files: int
    ranked: list[RankedFile]
    evidence: list[Evidence] = Field(description="What the model gets to judge. Never contains tests.")
    tests: list[RankedFile] = Field(description="Tests the ranking brought up. The graph decides this, not the model.")
    terms: list[TicketTerm]
    queries: list[QueryRecord]
    ms: float


# ---------------------------------------------------------------------------------------------------------------------
# The brief: analysis, plan, checks
# ---------------------------------------------------------------------------------------------------------------------

Role = Literal["edit", "check", "unaffected"]
"""``edit``: most likely to change. ``check``: less likely, or it uses something that most likely changes. Every piece
of evidence has a role, so none can be left out silently."""


class ImpactItem(Model):
    evidence_id: EvidenceId
    file: str
    symbol: str | None
    start_line: int
    end_line: int
    relation: Relation
    hops: int
    role: Role
    why: str
    note: str = Field(default="", description="What the graph says when it does not fit the model's label.")


class PlanStep(Model):
    n: int
    action: str
    evidence_ids: list[EvidenceId] = Field(description="What this step edits or checks. At least one.")


class NewName(Model):
    """Something the plan wants to create. Other unknown names in a plan are treated as mistakes."""

    name: str
    purpose: str


class Risk(Model):
    text: str
    evidence_id: EvidenceId


class Plan(Model):
    steps: list[PlanStep]
    new_names: list[NewName]
    risks: list[Risk]
    questions: list[str]


class Dependent(Model):
    """A direct user of something the plan edits, straight from the graph."""

    file: str
    symbol: str | None
    line: int
    via: EdgeKind
    uses: EvidenceId = Field(description="The edited evidence it depends on.")


class TestLink(Model):
    """A test that reaches the affected code."""

    file: str
    symbols: list[str]
    hops: int
    path: list[PathStep]


CriticCode = Literal[
    "unknown_name",
    "unplanned_edit",
    "empty_plan",
    "not_examined",
    "dismissed_dependent",
    "suspicious_text",
]
"""The first three send the plan back. The others are for the reviewer: the planner cannot fix them."""


class CriticFinding(Model):
    code: CriticCode
    severity: Literal["blocking", "warning"]
    message: str
    step: int | None = Field(default=None, description="Number of the plan step it is about.")
    evidence_ids: list[EvidenceId] = Field(default_factory=list)
    names: list[str] = Field(default_factory=list)
    injected: bool = Field(
        default=False, description="True when the fault was planted on purpose. It is never the model's mistake."
    )


class CriticReport(Model):
    """Result of the deterministic checks. They verify names and coverage; they do not judge the reasoning."""

    revision: int
    attempt: int = Field(
        description="1 for the first plan of a revision, then one more for each time it was sent back."
    )
    passed: bool = Field(description="No blocking finding.")
    names_checked: int
    names_verified: int
    citations: int = Field(description="Evidence ids cited by the plan. They always resolve, by construction.")
    dependents_total: int = Field(description="Files that directly use something the plan edits.")
    dependents_examined: int = Field(description="How many of those the model was shown.")
    findings: list[CriticFinding]
    action: Literal["accept", "revise", "give_up"]


class UnverifiedStep(Model):
    """A plan step that still names code which is not in the snapshot. It is shown, but it is not part of the plan."""

    action: str
    evidence_ids: list[EvidenceId]
    reason: str


Provider = Literal["ollama", "scripted"]
"""``scripted`` returns canned answers for tests. A brief it produced is marked as such everywhere it appears."""


class Provenance(Model):
    """Where a brief came from. Part of what is signed."""

    provider: Provider
    model: str
    model_digest: str | None = Field(description="Digest of the model that Ollama had loaded; null when scripted.")
    embedding_model: str
    embedding_digest: str | None
    seed: int
    prompt_version: str
    retrieval_config: str
    snapshot: str
    commit: str
    input_tokens: int
    output_tokens: int
    tokens_per_second: float | None
    ms: float = Field(description="Time spent by the model, over all calls that led to this revision.")


CheckStatus = Literal["passed", "unresolved"]


class Brief(Model):
    """What the reviewer signs. ``sha256`` covers the canonical JSON of every other field."""

    run_id: str
    revision: int
    ticket_title: str
    ticket_sha256: Sha256
    impacts: list[ImpactItem]
    plan: Plan
    unverified: list[UnverifiedStep]
    tests: list[TestLink]
    not_examined: list[Dependent] = Field(description="Direct users of edited code that did not fit into the evidence.")
    critic: CriticReport
    check_status: CheckStatus = Field(description="``unresolved`` when the checker gave up on this plan.")
    provenance: Provenance
    sha256: Sha256


# ---------------------------------------------------------------------------------------------------------------------
# Runs, sign-off, audit
# ---------------------------------------------------------------------------------------------------------------------

StepName = Literal["retrieve", "analyse", "plan", "critic", "signoff", "finalize"]
RunStatus = Literal["queued", "running", "awaiting_signoff", "approved", "closed", "failed", "cancelled"]
"""``closed``: bounced as often as allowed, so it ended without an approval."""

RunKind = Literal["interactive", "demo", "cli", "eval", "a2a"]
"""How a run was started. Set by the server from the request, never by a field the client fills in."""

Decision = Literal["approve", "bounce"]
ActorKind = Literal["human", "cli", "autopilot", "eval", "a2a", "system"]
"""Who acted: a browser page, a script, the demo's autopilot, an eval, another agent, or the engine itself. Every
action is labelled on its own, so a run that the autopilot started can be approved by the person who is watching."""


class PendingSignoff(Model):
    interrupt_id: str
    brief_sha256: Sha256
    revision: int
    requested_at: datetime


class RunSummary(Model):
    id: str
    kind: RunKind
    snapshot: str
    title: str
    status: RunStatus
    revision: int
    provider: Provider
    model: str
    created_at: datetime
    updated_at: datetime
    error: str | None = None


class RunDetail(RunSummary):
    ticket: str
    pending: PendingSignoff | None = None
    brief: Brief | None = None
    last_seq: int = Field(description="Sequence number of the newest stored event.")


AuditEvent = Literal[
    "run.created",
    "signoff.approve",
    "signoff.bounce",
    "run.approved",
    "run.closed",
    "run.cancelled",
    "run.failed",
    "run.purged",
]


class AuditEntry(Model):
    """One row of the append-only log. ``hash`` covers this row and ``prev_hash``, so edits are detectable."""

    seq: int
    ts: datetime
    run_id: str
    event: AuditEvent
    actor_kind: ActorKind
    os_user: str = Field(description="Local account the server runs under. There is no login.")
    claimed_name: str = Field(description="Free text typed by the reviewer; not verified.")
    feedback: str
    brief_sha256: str | None
    revision: int
    snapshot: str
    model: str
    model_digest: str | None
    prompt_version: str
    retrieval_config: str
    check_status: CheckStatus | None
    acknowledged_unresolved: bool = Field(description="The reviewer approved although the checker had given up.")
    prev_hash: str
    hash: Sha256


class AuditCheck(Model):
    intact: bool
    rows: int
    head: str
    broken_at: int | None = Field(default=None, description="First row whose hash does not match.")


class Span(Model):
    """One unit of work in a run's trace, stored locally in OpenTelemetry's shape."""

    span_id: str
    parent_id: str | None
    trace_id: str
    run_id: str | None
    name: str
    kind: Literal["run", "step", "llm", "embedding", "cypher", "other"]
    started_at: datetime
    ms: float | None = Field(description="Null while the span is still open.")
    status: Literal["ok", "error", "open"]
    attributes: dict[str, JsonValue]


# ---------------------------------------------------------------------------------------------------------------------
# Evals
# ---------------------------------------------------------------------------------------------------------------------

Ranker = Literal["vector", "vector+graph", "lexical", "lexical+graph", "hybrid", "hybrid+graph", "random", "churn"]


class EvalRow(Model):
    ranker: Ranker
    recall_at_10: float
    recall_at_5: float
    hit_at_1: float
    mrr: float
    ndcg_at_10: float


class EvalContrast(Model):
    """A paired comparison: ``treatment`` minus ``baseline`` over the same cases."""

    baseline: Ranker
    treatment: Ranker
    metric: Literal["recall_at_10"] = "recall_at_10"
    primary: bool
    mean_difference: float
    ci_low: float
    ci_high: float
    p_value: float
    wins: int
    ties: int
    losses: int
    verdict: Literal["better", "worse", "no detectable difference"]


class EvalCut(Model):
    """The rankings scored over all cases, or only over some of the cases or files."""

    name: Literal["all", "not_localized", "code_only"]
    cases: int
    rows: list[EvalRow]
    contrasts: list[EvalContrast]


class EvalReach(Model):
    """Starting from one edited file: how much of the rest one way of looking around finds."""

    way: Literal["dependents", "dependencies", "either", "similar", "same_folder"]
    found: float = Field(description="Share of the other edited files it leads to, averaged over the cases.")
    files: float = Field(description="How many files it leads to in all, on average.")


class EvalDiagnostics(Model):
    """Tells two kinds of misses apart: a search that starts in the wrong place, and a graph that leads elsewhere."""

    entry_points: dict[str, float] = Field(
        description="By text search: share of cases with an edited file among the starting points of the graph walk."
    )
    reach_cases: int = Field(description="Cases with at least two edited files.")
    reach: list[EvalReach]


class EvalCase(Model):
    id: str
    title: str
    commit: str | None = Field(description="Null for a pull request, which is known by its diff.")
    parent: str
    kind_of_change: str | None = None
    localized: bool = Field(description="The ticket names an edited file, or a symbol that is defined in one.")
    expected: list[str]
    top: dict[str, list[str]] = Field(description="First ten files returned by each ranker.")
    recall_at_10: dict[str, float]


Split = Literal["dev", "held-out", "all"]
Origin = Literal["demo", "public", "own"]


class EvalDataset(Model):
    name: str
    title: str
    origin: Origin = Field(description="`demo`: this project wrote the code and the tickets. `public`: strangers did.")
    ticket_source: str
    split: Split
    cases: int
    corpus_files_mean: float
    expected_files_mean: float
    not_indexed: int = Field(description="Edited files that no ranker can return, such as pictures and lock files.")
    localized_cases: int
    sites_resolved_share: float
    excluded: dict[str, int] = Field(default_factory=dict, description="Commits left out, counted by reason.")
    sha256: str


class EvalReport(Model):
    id: str
    created_at: datetime
    dataset: EvalDataset
    code_commit: str
    code_dirty: bool
    config_hash: str
    embedding_model: str
    embedding_digest: str | None
    scored_before: int = Field(description="How often these cases had been scored already. Always 0 for `dev`.")
    parameters_changed: bool = Field(description="Whether any earlier time was with other parameters of the retriever.")
    cuts: list[EvalCut] = Field(description="`all` comes first.")
    diagnostics: EvalDiagnostics
    cases: list[EvalCase]
    statement: list[str] = Field(description="What must be said next to the table, generated from the numbers.")
