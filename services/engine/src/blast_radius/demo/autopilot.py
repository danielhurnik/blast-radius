"""Plays the demo by itself.

It does what a person would do, through the same public API, and every sentence it shows is filled in from what the API
has just answered. Nothing is known beforehand: when a run goes wrong, the demo says so and stops.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from typing import Literal

from blast_radius.demo.repository import index_demo_repository
from blast_radius.errors import BlastError
from blast_radius.models.api import CreateRunRequest, DemoTicket, DemoUpdate, SignoffRequest
from blast_radius.models.domain import CriticReport, Decision, EvalReport, Evidence, ImpactItem
from blast_radius.models.events import (
    AnalysisReady,
    CriticReported,
    RetrievalReady,
    RunEvent,
    RunFailed,
    SignoffRequested,
)
from blast_radius.paths import Paths
from blast_radius.runtime.stack import Say, Stack
from blast_radius.terminal import event_line

Scenario = Literal["tour", "crash"]
Screen = Literal["run", "evals"]

_TICKET = "T03"
_NOTE = "Some sellers have already been paid a cent too little. Say how we find those payouts."
_WORDS_PER_SECOND = 3.6
_LOOK_EVERY = 0.5


class TakenOver(Exception):
    """Somebody pressed a key in the page. The demo does nothing after that."""


class DemoFailed(BlastError):
    code = "demo_failed"


class Autopilot:
    def __init__(self, stack: Stack, paths: Paths, *, say: Say, pace: float = 1.0) -> None:
        """``pace`` stretches or shortens the time for reading. Zero is for tests."""
        self._stack = stack
        self._client = stack.client
        self._paths = paths
        self._say = say
        self._pace = pace
        self._run_id: str | None = None
        self._screen: Screen = "run"

    async def play(self, scenario: Scenario) -> None:
        scenes: dict[Scenario, Callable[[str], Awaitable[None]]] = {"tour": self._tour, "crash": self._crash}
        await self._tell(
            "start", "Starting the graph database, the models and the index of the demo repository.", read=False
        )
        await self._stack.ready()
        await scenes[scenario](await index_demo_repository(self._client, self._paths))

    # -- scenes -------------------------------------------------------------------------------------------------------

    async def _tour(self, snapshot: str) -> None:
        """Search, judgement, a planted mistake, a decision against and one for the plan, a crash, and the evals."""
        ticket = await self._ticket()
        await self._tell(
            "ticket", f"{_who(ticket)} writes: \u201c{ticket.title}\u201d. It names no file and no function."
        )
        bounced = False
        async with aclosing(self._start(snapshot, ticket, inject_fault=True)) as events:
            async for event in events:
                match event:
                    case RetrievalReady():
                        await self._tell("search", search_caption(event.evidence, event.corpus_files))
                    case AnalysisReady() if not bounced:
                        await self._tell("judgement", judgement_caption(event.impacts))
                    case CriticReported():
                        await self._tell("check", check_caption(event.report))
                    case SignoffRequested() if not bounced:
                        await self._tell(
                            "bounce", f"Nothing happens without a decision. The brief goes back: \u201c{_NOTE}\u201d"
                        )
                        await self._decide(event, "bounce", _NOTE)
                        bounced = True
                    case SignoffRequested():
                        await self._kill_the_api()
                        if not await self._approve(event):
                            return
                    case _:
                        pass
        await self._show_audit()
        await self._show_evals()
        await self._tell("end", "Your turn. Choose another ticket, or paste one of your own.", finished=True)

    async def _crash(self, snapshot: str) -> None:
        """Only the pause: it survives the end of the process that was waiting."""
        ticket = await self._ticket()
        await self._tell("ticket", f"{_who(ticket)} writes: \u201c{ticket.title}\u201d.")
        async with aclosing(self._start(snapshot, ticket, inject_fault=False)) as events:
            async for event in events:
                if isinstance(event, SignoffRequested):
                    await self._kill_the_api()
                    if not await self._approve(event):
                        return
        await self._show_audit(finished=True)

    # -- acts ---------------------------------------------------------------------------------------------------------

    async def _ticket(self) -> DemoTicket:
        return next(ticket for ticket in await self._client.demo_tickets() if ticket.id == _TICKET)

    async def _start(self, snapshot: str, ticket: DemoTicket, *, inject_fault: bool) -> AsyncGenerator[RunEvent]:
        run = await self._client.start_run(
            CreateRunRequest(snapshot=snapshot, ticket=ticket.plain, inject_fault=inject_fault)
        )
        self._run_id = run.id
        await self._tell("start_run", "The agent starts. It has no tools and cannot change anything.", read=False)
        async with aclosing(self._client.events(run.id)) as events:
            async for event in events:
                line = event_line(event)
                if line is not None:
                    self._say(f"  {line}")
                yield event
                if isinstance(event, RunFailed):
                    raise DemoFailed(f"The run has failed: {event.error}")

    async def _approve(self, waiting: SignoffRequested) -> bool:
        brief = (await self._client.run(waiting.run_id)).brief
        if brief is not None and brief.check_status == "unresolved":
            await self._tell(
                "yours",
                "The check still objects to this plan. An autopilot may not approve such a brief, so you decide.",
                finished=True,
            )
            return False
        await self._decide(waiting, "approve")
        return True

    async def _decide(self, waiting: SignoffRequested, decision: Decision, feedback: str = "") -> None:
        await self._client.decide(
            waiting.run_id,
            SignoffRequest(
                decision=decision,
                feedback=feedback,
                interrupt_id=waiting.interrupt_id,
                brief_sha256=waiting.brief_sha256,
            ),
        )

    async def _kill_the_api(self) -> None:
        await self._tell("crash", "The new brief is waiting. Now the demo ends the API process, without any warning.")
        restart = await self._stack.restart_api()
        await self._stack.ready()
        await self._tell(
            "resume",
            f"Process {restart.old_pid} is gone. Process {restart.new_pid} answered after {restart.seconds:.1f} "
            "seconds and found the same brief still waiting, so it can be approved now.",
        )

    async def _show_audit(self, *, finished: bool = False) -> None:
        check = await self._client.check_audit()
        chain = "and the chain is intact" if check.intact else f"but the chain is broken at row {check.broken_at}"
        await self._tell(
            "audit",
            "Approved. The audit log says that the autopilot did it and not a person. "
            f"Each of its {check.rows} rows contains the hash of the one before, {chain}.",
            finished=finished,
        )

    async def _show_evals(self) -> None:
        report = headline(await self._client.evals())
        if report is not None:
            self._screen = "evals"
            found = report.dataset
            await self._tell(
                "evals",
                f"How good is the search? Measured with {found.cases} real changes to {found.title}: "
                f"{report.statement[0]}",
            )

    # -- captions -----------------------------------------------------------------------------------------------------

    async def _tell(self, beat: str, caption: str, *, read: bool = True, finished: bool = False) -> None:
        """Show a sentence and leave time to read it."""
        news = DemoUpdate(beat=beat, caption=caption, run_id=self._run_id, show=self._screen, finished=finished)
        if (await self._client.update_demo(news)).taken_over:
            raise TakenOver
        self._say(caption)
        if read and not finished:
            await self._wait(max(2.5, len(caption.split()) / _WORDS_PER_SECOND) * self._pace)

    async def _wait(self, seconds: float) -> None:
        while seconds > 0:
            await asyncio.sleep(min(seconds, _LOOK_EVERY))
            seconds -= _LOOK_EVERY
            if (await self._client.demo()).taken_over:
                raise TakenOver


def _who(ticket: DemoTicket) -> str:
    """``seller, Odalys`` is how tickets name their author."""
    role, _, name = ticket.reporter.partition(", ")
    return f"{name}, a {role}," if name else role


def search_caption(evidence: list[Evidence], corpus_files: int) -> str:
    starts = {item.file for item in evidence if item.relation == "entry"}
    reached = {item.file for item in evidence} - starts
    return (
        f"Out of {corpus_files} files, words and meaning lead to {_count(len(starts), 'file')}. From there the code "
        f"graph leads to {_count(len(reached), 'more')} that are connected with them."
    )


def judgement_caption(impacts: list[ImpactItem]) -> str:
    roles = Counter(impact.role for impact in impacts)
    return (
        f"A small model on this computer has judged {_count(len(impacts), 'piece')} of code, one after the other. "
        f"Most likely to change: {roles['edit']}. Worth checking: {roles['check']}. "
        f"Not affected: {roles['unaffected']}."
    )


def check_caption(report: CriticReport) -> str:
    planted = [name for finding in report.findings if finding.injected for name in finding.names]
    if planted:
        return (
            f"This demo has planted a file in the plan that does not exist: {planted[0]}. The check looks up every "
            "name in the graph, has found it, and sends the plan back."
        )
    blocking = [finding for finding in report.findings if finding.severity == "blocking"]
    names = f"The check has looked up {_count(report.names_checked, 'name')} in the graph"
    if not blocking:
        return f"{names}. All of them exist, and the brief is ready for a decision."
    if report.action == "revise":
        return f"{names} and sends the plan back: {blocking[0].message}"
    return f"{names} and still objects: {blocking[0].message} The brief says so on its first page."


def headline(reports: list[EvalReport]) -> EvalReport | None:
    """The result that counts most: code and tickets that other people wrote, with the most cases."""
    return max(reports, key=lambda report: (report.dataset.origin == "public", report.dataset.cases), default=None)


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}" if number == 1 or thing == "more" else f"{number} {thing}s"
