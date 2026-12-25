from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from langgraph.errors import GraphInterrupt
from opentelemetry.util.types import AnyValue

from blast_radius._environment import quiet_environment
from blast_radius.models.domain import Span
from blast_radius.scripted import HashingEmbedder
from blast_radius.tracing import ANSWER, PROMPT, QUERY_PARAMETER, Tracing, span
from blast_radius.tracing.store import MAX_TEXT


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "traces.db"


@pytest.fixture
def tracing(path: Path) -> Iterator[Tracing]:
    opened = Tracing(path, keep_content=True)
    yield opened
    opened.close()


def message(text: str) -> AnyValue:
    return [{"role": "user", "parts": [{"type": "text", "content": text}]}]


def tree(spans: list[Span]) -> dict[str, str | None]:
    """Name of every span and name of its parent."""
    names = {item.span_id: item.name for item in spans}
    return {item.name: names[item.parent_id] if item.parent_id else None for item in spans}


async def test_work_is_recorded_below_the_step_it_belongs_to(tracing: Tracing) -> None:
    async def query(number: int) -> None:
        with span(f"query {number}", "cypher", rows=number):
            await asyncio.sleep(0)

    with tracing.run("r1"):
        with span("retrieve", "step"):
            await asyncio.gather(query(1), query(2))
        with span("plan", "step"), span("chat", "llm") as call:
            call.set_attribute("gen_ai.usage.output_tokens", 12)

    spans = await tracing.spans("r1")
    root = "invoke_workflow blast-radius"
    assert tree(spans) == {
        root: None,
        "retrieve": root,
        "query 1": "retrieve",
        "query 2": "retrieve",
        "plan": root,
        "chat": "plan",
    }
    assert [item.kind for item in spans] == ["run", "step", "cypher", "cypher", "step", "llm"]
    assert {(item.status, item.run_id) for item in spans} == {("ok", "r1")}
    assert len({item.trace_id for item in spans}) == 1
    assert spans[3].attributes == {"rows": 2}
    assert spans[-1].attributes == {"gen_ai.usage.output_tokens": 12}


def test_outside_a_run_nothing_is_recorded(tracing: Tracing, path: Path) -> None:
    with span("ingest", "cypher") as unrecorded:
        unrecorded.set_attribute("rows", 3)
    with tracing.run("r1"):
        pass
    with span("later", "cypher"):
        pass
    tracing.close()
    assert b"ingest" not in path.read_bytes()
    assert b"later" not in path.read_bytes()


async def test_an_open_span_is_visible_before_it_ends(tracing: Tracing) -> None:
    with tracing.run("r1"), span("plan", "step"):
        during = await tracing.spans("r1")
    assert [(item.name, item.status, item.ms) for item in during][1] == ("plan", "open", None)
    assert [item.status for item in await tracing.spans("r1")] == ["ok", "ok"]


async def test_two_runs_at_the_same_time_do_not_mix(tracing: Tracing) -> None:
    async def run(name: str) -> None:
        with tracing.run(name):
            for number in range(3):
                with span(f"{name} step {number}", "step"):
                    await asyncio.sleep(0)
                    with span(f"{name} query {number}", "cypher"):
                        await asyncio.sleep(0)

    await asyncio.gather(run("a"), run("b"))
    for name in ("a", "b"):
        spans = await tracing.spans(name)
        assert len(spans) == 7
        assert len({item.trace_id for item in spans}) == 1
        parents = tree(spans)
        assert all(parents[f"{name} query {number}"] == f"{name} step {number}" for number in range(3))


async def test_a_run_stays_one_trace_across_a_pause_and_a_restart(tracing: Tracing, path: Path) -> None:
    with tracing.run("r1"), span("plan", "step"):
        pass
    with tracing.run("r1"), span("plan again", "step"):
        pass
    tracing.close()

    reopened = Tracing(path, keep_content=True)
    with reopened.run("r1"), span("finalize", "step"):
        pass
    spans = await reopened.spans("r1")
    reopened.close()

    assert len({item.trace_id for item in spans}) == 1
    first, _, second, again, third, final = spans
    assert [item.name for item in spans if item.parent_id is None] == [first.name]
    assert (second.parent_id, third.parent_id) == (first.span_id, first.span_id)
    assert (again.parent_id, final.parent_id) == (second.span_id, third.span_id)
    assert {second.name, third.name} == {"resume blast-radius"}


async def test_spans_of_a_killed_process_end_with_its_last_sign_of_life(tracing: Tracing, path: Path) -> None:
    with tracing.run("r1"), span("analyse", "step"):
        with span("query", "cypher"):
            await asyncio.sleep(0.01)
        with span("chat", "llm", model="gemma3:4b"):
            # What a new process finds in the file after this one was killed right here.
            survivor = Tracing(path, keep_content=True)
            root, step, query, chat = await survivor.spans("r1")
            survivor.close()
    assert [item.status for item in (root, step, query, chat)] == ["error", "error", "ok", "error"]
    assert chat.attributes == {"model": "gemma3:4b", "error.type": "ProcessEnded"}
    assert chat.ms == 0
    assert query.ms is not None
    assert step.ms is not None
    assert step.ms >= query.ms


async def test_a_failure_is_named_on_every_span_it_passes(tracing: Tracing) -> None:
    with pytest.raises(ValueError, match="no such file"), tracing.run("r1"), span("critic", "step"):
        with span("fine", "cypher"):
            pass
        raise ValueError("no such file")
    root, step, fine = await tracing.spans("r1")
    assert (root.status, step.status, fine.status) == ("error", "error", "ok")
    assert step.attributes == {"error.type": "ValueError", "exception.message": "no such file"}
    assert step.ms is not None


async def test_a_cancelled_step_is_closed_and_marked(tracing: Tracing) -> None:
    started = asyncio.Event()

    async def work() -> None:
        with tracing.run("r1"), span("analyse", "step"):
            started.set()
            await asyncio.sleep(30)

    task = asyncio.create_task(work())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    spans = await tracing.spans("r1")
    assert [(item.status, item.attributes["error.type"]) for item in spans] == [("error", "CancelledError")] * 2


async def test_a_pause_for_the_reviewer_is_not_an_error(tracing: Tracing) -> None:
    with pytest.raises(GraphInterrupt), tracing.run("r1"), span("signoff", "step"):
        raise GraphInterrupt
    assert [item.status for item in await tracing.spans("r1")] == ["ok", "ok"]


def test_content_never_reaches_the_file_when_it_is_switched_off(path: Path) -> None:
    def record(keep_content: bool) -> bytes:
        file = path.with_name(f"{keep_content}.db")
        tracing = Tracing(file, keep_content=keep_content)
        parameter = {f"{QUERY_PARAMETER}terms": "secret-parameter"}
        with pytest.raises(ValueError, match="secret"), tracing.run("r1"):
            with span("search", "cypher", rows=7, **parameter):
                pass
            with span("chat", "llm", model="gemma3:4b", **{PROMPT: message("secret-prompt")}) as call:
                call.set_attribute(ANSWER, "secret-answer")
                raise ValueError("secret-error")
        tracing.close()
        return file.read_bytes()

    secrets = [b"secret-parameter", b"secret-prompt", b"secret-answer", b"secret-error"]
    kept, dropped = record(True), record(False)
    assert all(secret in kept for secret in secrets)
    assert b"secret" not in dropped
    # Everything that is not content is still there.
    for harmless in (b'"rows": 7', b"gemma3:4b", b"ValueError"):
        assert harmless in dropped


async def test_long_texts_are_cut_and_say_so(tracing: Tracing) -> None:
    with tracing.run("r1"), span("chat", "llm", **{PROMPT: message("x" * (MAX_TEXT + 5))}):
        pass
    shown = (await tracing.spans("r1"))[1].attributes[PROMPT]
    assert shown == [{"role": "user", "parts": [{"type": "text", "content": "x" * MAX_TEXT + "... 5 more characters"}]}]


async def test_work_shorter_than_a_tick_of_the_wall_clock_is_measured(tracing: Tracing) -> None:
    with tracing.run("r1"):
        for _ in range(30):
            with span("quick", "cypher"):
                pass
    quick = (await tracing.spans("r1"))[1:]
    assert all(item.ms is not None and item.ms > 0 for item in quick)
    starts = [item.started_at for item in quick]
    assert starts == sorted(set(starts))


async def test_a_trace_that_cannot_be_written_does_not_stop_the_run(
    tracing: Tracing, caplog: pytest.LogCaptureFixture
) -> None:
    finished = False
    with caplog.at_level(logging.WARNING), tracing.run("r1"):
        tracing.close()
        with span("plan", "step"):
            finished = True
    assert finished
    assert "could not be stored" in caplog.text


async def test_deleting_one_run_leaves_the_others(tracing: Tracing) -> None:
    for run_id in ("r1", "r2"):
        with tracing.run(run_id), span("plan", "step"):
            pass
    await tracing.delete("r1")
    assert await tracing.spans("r1") == []
    assert len(await tracing.spans("r2")) == 2


async def test_the_text_of_a_deleted_run_is_gone_from_the_files(tracing: Tracing, path: Path) -> None:
    def files() -> bytes:
        return path.read_bytes() + path.with_name("traces.db-wal").read_bytes()

    with tracing.run("r1"), span("chat", "llm", **{PROMPT: message("a confidential ticket")}):
        pass
    assert b"a confidential ticket" in files()
    await tracing.delete("r1")
    assert b"a confidential ticket" not in files()


async def test_embedding_a_ticket_is_part_of_the_trace(tracing: Tracing) -> None:
    with tracing.run("r1"):
        await HashingEmbedder().query("a ticket")
    embedding = (await tracing.spans("r1"))[1]
    assert (embedding.name, embedding.kind) == ("embeddings scripted-hashing", "embedding")


def test_settings_for_other_programs_cannot_empty_the_trace() -> None:
    environment = {"OTEL_SDK_DISABLED": "true", "otel_attribute_value_length_limit": "10", "HOTEL_ROOMS": "4"}
    quiet_environment(environment)
    assert [name for name in environment if "OTEL" in name.upper()] == ["HOTEL_ROOMS"]
