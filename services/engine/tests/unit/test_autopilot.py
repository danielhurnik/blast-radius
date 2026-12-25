"""The demo's autopilot against a made-up Blast Radius: what it does, in which order, and when it must not act."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Iterable, Sequence
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import pytest

from blast_radius.demo import autopilot
from blast_radius.demo.autopilot import Autopilot, DemoFailed, Scenario, TakenOver, headline
from blast_radius.models.api import CreateRunRequest, DemoState, DemoTicket, DemoUpdate, SignoffRequest
from blast_radius.models.domain import (
    AuditCheck,
    CriticFinding,
    CriticReport,
    EvalReport,
    Evidence,
    ImpactItem,
    Relation,
    Role,
)
from blast_radius.models.events import (
    AnalysisReady,
    CriticReported,
    RetrievalReady,
    RunEvent,
    RunFailed,
    RunFinished,
    SignoffRequested,
)
from blast_radius.paths import Paths
from blast_radius.runtime.stack import Restart, Stack

BASE: dict[str, Any] = {"seq": 1, "run_id": "r1", "ts": datetime(2026, 12, 24, tzinfo=UTC)}


def evidence(n: int, relation: Relation, file: str) -> Evidence:
    return Evidence(
        id=f"E{n:02}",
        file=file,
        symbol="f",
        kind="function",
        start_line=1,
        end_line=2,
        relation=relation,
        hops=0 if relation == "entry" else 1,
        found_by=["lexical"],
        rank=n,
        path=[],
        snippet="",
    )


def impact(n: int, role: Role) -> ImpactItem:
    return ImpactItem(
        evidence_id=f"E{n:02}",
        file="a.py",
        symbol="f",
        start_line=1,
        end_line=2,
        relation="entry",
        hops=0,
        role=role,
        why="",
    )


def check(*findings: CriticFinding, action: str = "accept") -> CriticReported:
    report = CriticReport.model_validate(
        {
            "revision": 1,
            "attempt": 1,
            "passed": not findings,
            "names_checked": 4,
            "names_verified": 4,
            "citations": 3,
            "dependents_total": 0,
            "dependents_examined": 0,
            "findings": list(findings),
            "action": action,
        }
    )
    return CriticReported(**BASE, report=report)


FOUND = RetrievalReady(
    **BASE,
    corpus_files=120,
    evidence=[
        evidence(1, "entry", "a.py"),
        evidence(2, "entry", "a.py"),
        evidence(3, "dependent", "b.py"),
        evidence(4, "dependency", "c.py"),
    ],
    tests=[],
    queries=[],
    config_hash="0" * 12,
    ms=1,
)
JUDGED = AnalysisReady(**BASE, revision=1, impacts=[impact(1, "edit"), impact(2, "check"), impact(3, "unaffected")])
PLANTED = check(
    CriticFinding(
        code="unknown_name",
        severity="blocking",
        message="`rules.py` does not exist.",
        names=["rules.py"],
        injected=True,
    ),
    action="revise",
)
DONE = RunFinished(**BASE, outcome="approved", ms=1)


def asks(revision: int) -> SignoffRequested:
    return SignoffRequested(**BASE, interrupt_id=f"i{revision}", brief_sha256=f"{revision}" * 64, revision=revision)


TOUR: list[RunEvent] = [FOUND, JUDGED, PLANTED, check(), asks(1), JUDGED, check(), asks(2), DONE]


class MadeUp:
    """The API and the supervisor in one. Whatever it is asked to do is written down."""

    def __init__(self, events: Iterable[RunEvent], *, unresolved: bool = False, taken_over_at: str = "") -> None:
        self._events = list(events)
        self._unresolved = unresolved
        self._taken_over_at = taken_over_at
        self.reports: Sequence[EvalReport] = []
        self.said: list[DemoUpdate] = []
        self.decisions: list[SignoffRequest] = []
        self.started: list[CreateRunRequest] = []
        self.restarts = 0

    @property
    def client(self) -> MadeUp:
        return self

    @property
    def beats(self) -> list[str]:
        return [update.beat for update in self.said]

    def caption(self, beat: str) -> str:
        return next(update.caption for update in self.said if update.beat == beat)

    async def ready(self) -> None: ...

    async def restart_api(self) -> Restart:
        self.restarts += 1
        return Restart(old_pid=100, new_pid=200, seconds=1.25)

    async def demo_tickets(self) -> list[DemoTicket]:
        words = {"plain": "I got a cent less.", "developer": "Rounding is off."}
        return [
            DemoTicket(id="T01", title="Other", reporter="support", **words),
            DemoTicket(id="T03", title="A cent short", reporter="seller, Odalys", **words),
        ]

    async def start_run(self, request: CreateRunRequest) -> SimpleNamespace:
        self.started.append(request)
        return SimpleNamespace(id="r1")

    async def events(self, run_id: str) -> AsyncGenerator[RunEvent]:
        for event in self._events:
            yield event

    async def run(self, run_id: str) -> SimpleNamespace:
        status = "unresolved" if self._unresolved else "passed"
        return SimpleNamespace(brief=SimpleNamespace(check_status=status))

    async def decide(self, run_id: str, request: SignoffRequest) -> None:
        self.decisions.append(request)

    async def check_audit(self) -> AuditCheck:
        return AuditCheck(intact=True, rows=5, head="")

    async def evals(self) -> Sequence[EvalReport]:
        return self.reports

    async def update_demo(self, news: DemoUpdate) -> DemoState:
        self.said.append(news)
        return DemoState(active=True, taken_over=news.beat == self._taken_over_at)

    async def demo(self) -> DemoState:
        return DemoState(active=True)


@pytest.fixture(autouse=True)
def indexed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def index(client: object, paths: Paths) -> str:
        return "ledger@02ef74f5e3a8"

    monkeypatch.setattr(autopilot, "index_demo_repository", index)


async def play(world: MadeUp, tmp_path: Any, scenario: Scenario = "tour") -> list[str]:
    printed: list[str] = []
    await Autopilot(cast(Stack, world), Paths(tmp_path), say=printed.append, pace=0).play(scenario)
    return printed


async def test_the_tour(tmp_path: Any) -> None:
    world = MadeUp(TOUR)
    printed = await play(world, tmp_path)

    assert world.beats == [
        "start",
        "ticket",
        "start_run",
        "search",
        "judgement",
        "check",
        "check",
        "bounce",
        "check",
        "crash",
        "resume",
        "audit",
        "end",
    ]
    assert [(made.decision, made.interrupt_id, made.brief_sha256[0]) for made in world.decisions] == [
        ("bounce", "i1", "1"),
        ("approve", "i2", "2"),
    ]
    assert world.restarts == 1
    assert (world.started[0].inject_fault, world.started[0].ticket) == (True, "I got a cent less.")
    assert [update.finished for update in world.said] == [False] * 12 + [True]
    assert world.caption("ticket") in printed


async def test_captions_come_from_what_was_answered(tmp_path: Any) -> None:
    world = MadeUp(TOUR)
    await play(world, tmp_path)
    assert world.caption("ticket").startswith("Odalys, a seller, writes: \u201cA cent short\u201d.")
    assert world.caption("search") == (
        "Out of 120 files, words and meaning lead to 1 file. From there the code graph leads to 2 more that are "
        "connected with them."
    )
    assert world.caption("judgement").endswith(
        "3 pieces of code, one after the other. Most likely to change: 1. Worth checking: 1. Not affected: 1."
    )
    assert "planted a file in the plan that does not exist: rules.py." in world.caption("check")
    assert "Process 100 is gone. Process 200 answered after 1.2 seconds" in world.caption("resume")


async def test_a_brief_with_an_open_objection_is_left_to_the_person(tmp_path: Any) -> None:
    objection = CriticFinding(code="unknown_name", severity="blocking", message="`x.py` does not exist.")
    world = MadeUp([FOUND, JUDGED, asks(1), check(objection, action="give_up"), asks(2), DONE], unresolved=True)
    await play(world, tmp_path)
    assert [made.decision for made in world.decisions] == ["bounce"]
    assert (world.beats[-1], world.said[-1].finished) == ("yours", True)


async def test_nothing_is_done_after_somebody_has_taken_over(tmp_path: Any) -> None:
    world = MadeUp(TOUR, taken_over_at="bounce")
    with pytest.raises(TakenOver):
        await play(world, tmp_path)
    assert world.beats[-1] == "bounce"
    assert (world.decisions, world.restarts) == ([], 0)


async def test_a_run_that_fails_ends_the_demo_with_its_reason(tmp_path: Any) -> None:
    world = MadeUp([FOUND, RunFailed(**BASE, step="analyse", error="Ollama stopped.")])
    with pytest.raises(DemoFailed, match=r"Ollama stopped\."):
        await play(world, tmp_path)
    assert world.decisions == []


async def test_the_crash_alone(tmp_path: Any) -> None:
    world = MadeUp([FOUND, JUDGED, check(), asks(1), DONE])
    await play(world, tmp_path, "crash")
    assert world.beats == ["start", "ticket", "start_run", "crash", "resume", "audit"]
    assert not world.started[0].inject_fault
    assert [made.decision for made in world.decisions] == ["approve"]
    assert world.said[-1].finished


def report(name: str, origin: str, cases: int) -> EvalReport:
    dataset = SimpleNamespace(origin=origin, cases=cases, title=name)
    return cast(EvalReport, SimpleNamespace(dataset=dataset, statement=[f"{name} was scored.", "More."]))


def test_strangers_code_counts_more_than_our_own() -> None:
    reports = [report("Ledger", "demo", 90), report("Flask", "public", 11), report("Requests", "public", 44)]
    best = headline(reports)
    assert best is not None
    assert best.dataset.title == "Requests"
    assert headline([]) is None


async def test_the_evals_are_shown_when_there_are_any(tmp_path: Any) -> None:
    world = MadeUp(TOUR)
    world.reports = [report("Requests", "public", 44)]
    await play(world, tmp_path)
    shown = next(update for update in world.said if update.beat == "evals")
    assert shown.caption.endswith("Measured with 44 real changes to Requests: Requests was scored.")
    assert (shown.show, world.said[-1].show) == ("evals", "evals")
