"""A run from the ticket to the decision, as whoever uses the runner sees it."""

from __future__ import annotations

import asyncio
import sqlite3
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from neo4j import AsyncDriver

from blast_radius.agent.brief import to_markdown
from blast_radius.agent.nodes import MAX_REVISIONS
from blast_radius.errors import Conflict, Invalid, NotFound, StaleSignoff, Unavailable
from blast_radius.models.api import SignoffRequest
from blast_radius.models.domain import RunStatus
from blast_radius.models.events import (
    TERMINAL_EVENTS,
    CriticReported,
    LlmDelta,
    PlanReady,
    RunQueued,
    StepFinished,
    StepStarted,
)
from blast_radius.ollama import ChatStream
from blast_radius.scripted import ScriptedChat
from tests.conftest import TestServer
from tests.engine import Engine, StuckWriter, engine, indexed

pytestmark = pytest.mark.neo4j

SNAPSHOT = "handmade-agent@000000000001"


@pytest.fixture(scope="module", autouse=True)
def snapshot(neo4j_server: TestServer) -> Iterator[None]:
    with indexed(neo4j_server, SNAPSHOT):
        yield


class Stubborn(ScriptedChat):
    """Every plan names something that does not exist."""

    def answer(
        self, prompt: str, *, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> ChatStream:
        stream = super().answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)

        async def pieces() -> Any:
            text = "".join([piece async for piece in stream])
            yield text.replace("Change `", "Call `round_total_twice()` in `")

        return ChatStream(pieces(), stream.stats)


async def audited(agent: Engine) -> list[str]:
    return [entry.event for entry in reversed(await agent.audit.entries())]


# -- the way to a decision ------------------------------------------------------------------------------------------


async def test_a_ticket_becomes_a_brief_and_the_brief_an_approval(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        await agent.question(run_id)
        first = (await agent.runs.detail(run_id)).brief
        assert first is not None
        assert (first.revision, first.check_status) == (1, "passed")
        assert first.plan.steps

        await agent.decide(run_id, "bounce", feedback="Also change the tests.", reviewer="Eva")
        await agent.question(run_id)
        second = (await agent.runs.detail(run_id)).brief
        assert second is not None
        assert (second.revision, second.sha256 != first.sha256) == (2, True)
        assert second.impacts == first.impacts  # a comment asks for another plan and not for another search

        answer = await agent.decide(run_id, "approve", reviewer="Eva")
        assert (await agent.runner.wait(run_id)).status == "approved"
        assert (answer.audit.brief_sha256, answer.audit.claimed_name) == (second.sha256, "Eva")
        assert await audited(agent) == ["run.created", "signoff.bounce", "signoff.approve", "run.approved"]
        assert "no model" in to_markdown(second).lower()

        events = await agent.runs.events(run_id)
        assert [event.seq for event in events] == list(range(1, len(events) + 1))
        assert events[-1].type in TERMINAL_EVENTS
        started = Counter(event.step for event in events if isinstance(event, StepStarted))
        assert started == {"retrieve": 1, "analyse": 1, "plan": 2, "critic": 2, "signoff": 2, "finalize": 1}
        assert started == Counter(event.step for event in events if isinstance(event, StepFinished))


async def test_a_planted_fault_is_caught_and_repaired(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start(inject_fault=True)
        await agent.question(run_id)
        events = await agent.runs.events(run_id)
        reports = [event.report for event in events if isinstance(event, CriticReported)]
        assert [report.action for report in reports] == ["revise", "accept"]
        assert all(finding.injected for finding in reports[0].findings if finding.severity == "blocking")
        assert [event.attempt for event in events if isinstance(event, PlanReady)] == [1, 2]
        brief = (await agent.runs.detail(run_id)).brief
        assert brief is not None and brief.check_status == "passed"


async def test_the_third_bounce_closes_the_run(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        for revision in range(1, MAX_REVISIONS + 1):
            assert (await agent.question(run_id)).revision == revision
            await agent.decide(run_id, "bounce", feedback="Not yet.")
        run = await agent.runner.wait(run_id)
        assert (run.status, run.revision) == ("closed", MAX_REVISIONS)
        assert (await audited(agent))[-1] == "run.closed"


async def test_every_call_of_a_run_is_part_of_one_trace(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        await agent.review(run_id)
        spans = await agent.tracing.spans(run_id)
    by_id = {span.span_id: span for span in spans}
    parents = {(span.kind, by_id[span.parent_id].kind if span.parent_id else None) for span in spans}
    assert parents >= {("run", None), ("step", "run"), ("llm", "step"), ("cypher", "step")}
    assert {parent for kind, parent in parents if kind in ("llm", "cypher", "embedding")} == {"step"}
    assert all(span.ms is not None for span in spans)


# -- decisions ------------------------------------------------------------------------------------------------------


async def test_of_two_decisions_at_once_one_counts(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        asked = await agent.question(run_id)
        requests = [
            SignoffRequest(
                decision=decision, feedback=words, interrupt_id=asked.interrupt_id, brief_sha256=asked.brief_sha256
            )
            for decision, words in (("approve", ""), ("bounce", "No."), ("approve", ""))
        ]
        answers = await asyncio.gather(
            *(agent.runner.decide(run_id, request, actor="human") for request in requests), return_exceptions=True
        )
        assert sum(isinstance(answer, StaleSignoff) for answer in answers) in (1, 2)
        given = [answer for answer in answers if not isinstance(answer, BaseException)]
        assert len({answer.audit.hash for answer in given}) == 1  # a second click gets the answer of the first
        assert len([event for event in await audited(agent) if event.startswith("signoff.")]) == 1


async def test_an_old_page_cannot_decide_on_the_new_brief(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        old = await agent.question(run_id)
        await agent.decide(run_id, "bounce", feedback="Not yet.")
        new = await agent.question(run_id)
        for interrupt, brief in ((old.interrupt_id, old.brief_sha256), (new.interrupt_id, old.brief_sha256)):
            request = SignoffRequest(decision="approve", interrupt_id=interrupt, brief_sha256=brief)
            with pytest.raises(StaleSignoff):
                await agent.runner.decide(run_id, request, actor="human")
        assert (await agent.runs.record(run_id)).status == "awaiting_signoff"


async def test_a_bounce_needs_a_reason(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        with pytest.raises(Invalid, match="Say what is wrong"):
            await agent.decide(run_id, "bounce", feedback="  \n ")
        assert (await agent.runs.record(run_id)).pending is not None


async def test_a_brief_the_check_objects_to_needs_a_person_who_says_so(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT, chat=Stubborn()) as agent:
        run_id = await agent.start()
        await agent.question(run_id)
        brief = (await agent.runs.detail(run_id)).brief
        assert brief is not None and brief.check_status == "unresolved"
        assert brief.unverified
        with pytest.raises(Conflict, match="confirm"):
            await agent.decide(run_id, "approve")
        with pytest.raises(Conflict, match="autopilot"):
            await agent.decide(run_id, "approve", actor="autopilot", acknowledge_unresolved=True)
        answer = await agent.decide(run_id, "approve", acknowledge_unresolved=True)
        assert answer.audit.acknowledged_unresolved
        assert (await agent.runner.wait(run_id)).status == "approved"


# -- several runs, and the end of one -------------------------------------------------------------------------------


async def test_runs_wait_for_each_other_in_the_order_they_came(tmp_path: Path, driver: AsyncDriver) -> None:
    chat = StuckWriter()
    async with engine(tmp_path, driver, SNAPSHOT, chat=chat) as agent:
        first, second, third = [await agent.start() for _ in range(3)]
        await chat.is_writing.wait()
        assert [(await agent.runs.record(run)).status for run in (first, second)] == ["running", "queued"]
        ahead = [event.ahead for event in await agent.runs.events(third) if isinstance(event, RunQueued)]
        assert ahead == [2]
        assert (await agent.runner.cancel(second, actor="human")).status == "cancelled"
        chat.go.set()
        for run in (first, third):
            assert (await agent.review(run)).status == "approved"


@pytest.mark.parametrize("status", ["queued", "running", "awaiting_signoff"])
async def test_a_run_can_be_cancelled_whatever_it_is_doing(
    tmp_path: Path, driver: AsyncDriver, status: RunStatus
) -> None:
    chat = StuckWriter()
    async with engine(tmp_path, driver, SNAPSHOT, chat=chat) as agent:
        run_id = await agent.start()
        await chat.is_writing.wait()
        if status == "queued":
            run_id = await agent.start()
        elif status == "awaiting_signoff":
            chat.go.set()
            await agent.question(run_id)
        assert (await agent.runs.record(run_id)).status == status
        both = await asyncio.gather(*(agent.runner.cancel(run_id, actor="human") for _ in range(2)))
        assert [run.status for run in both] == ["cancelled", "cancelled"]
        assert [event.type for event in await agent.runs.events(run_id)].count("run.cancelled") == 1
        assert (await audited(agent)).count("run.cancelled") == 1
        assert agent.gate.ahead == (1 if status == "queued" else 0)
        with pytest.raises(Conflict, match="already ended"):
            await agent.runner.cancel(run_id, actor="human")
        with pytest.raises(StaleSignoff):
            await agent.runner.decide(
                run_id, SignoffRequest(decision="approve", interrupt_id="x", brief_sha256="0" * 64), actor="human"
            )


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (Unavailable("Ollama has stopped answering."), "Ollama has stopped answering."),
        (ValueError("a line of somebody's source code"), "Something broke inside the agent (ValueError)."),
    ],
)
async def test_what_goes_wrong_ends_one_run_and_not_the_next(
    tmp_path: Path, driver: AsyncDriver, error: Exception, said: str
) -> None:
    async with engine(tmp_path, driver, SNAPSHOT, chat=ScriptedChat([error])) as agent:
        broken, fine = await agent.start(), await agent.start()
        run = await agent.runner.wait(broken)
        assert run.status == "failed"
        assert run.error is not None and run.error.startswith(said)
        last = (await agent.runs.events(broken))[-1]
        assert last.type == "run.failed" and last.step == "analyse"
        await agent.question(fine)


async def test_what_the_model_writes_can_be_followed(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        await agent.question(run_id)
        events = await agent.runs.events(run_id)
        assert "steps" in "".join(
            event.text for event in events if isinstance(event, LlmDelta) and event.step == "plan"
        )


async def test_nothing_of_a_deleted_run_can_be_read_in_the_files(tmp_path: Path, driver: AsyncDriver) -> None:
    def files_with(words: bytes) -> set[str]:
        return {file.name for file in tmp_path.iterdir() if words in file.read_bytes()}

    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        kept = await agent.start("Something else entirely about the invoices")
        await agent.review(kept)
        run_id = await agent.start("The invoice total is wrong for zanzibar " * 40)
        with pytest.raises(Conflict, match="Cancel it first"):
            await agent.runner.purge(run_id, actor="human")
        await agent.review(run_id)
        assert {name.partition(".")[0] for name in files_with(b"zanzibar")} == {"blast", "checkpoints", "traces"}

        await agent.runner.purge(run_id, actor="human")
        assert files_with(b"zanzibar") == set()
        with pytest.raises(NotFound):
            await agent.runs.record(run_id)
        assert (await audited(agent))[-1] == "run.purged"
        assert await agent.runs.events(kept)
        assert await agent.tracing.spans(kept)
    with sqlite3.connect(tmp_path / "blast.db") as conn:
        assert conn.execute("SELECT count(*) FROM run_events WHERE run_id = ?", (run_id,)).fetchone() == (0,)
    conn.close()
