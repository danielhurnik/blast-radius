"""The client of the command line and the demo, against a real server that also goes away in between."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from blast_radius.client import BlastClient, Refused, _refusal
from blast_radius.errors import Unavailable
from blast_radius.hub import EventHub
from blast_radius.models.events import RunEvent, RunFinished, RunQueued, StepStarted
from blast_radius.paths import Paths
from blast_radius.storage.db import Database
from blast_radius.storage.runs import RunStore
from tests.serving import free_port, serving, until

RUN = "run-1"


@pytest.fixture
async def runs(db: Database) -> AsyncIterator[RunStore]:
    store = RunStore(db)
    await store.create(
        run_id=RUN,
        kind="cli",
        snapshot="ledger@000000000000",
        title="Payouts are a cent short",
        ticket="Payouts are a cent short",
        channels=["lexical"],
        inject_fault=False,
        provider="scripted",
        model="scripted-fixture",
    )
    await store.append(RunQueued, RUN, ahead=0)
    await store.append(StepStarted, RUN, step="retrieve", revision=1, attempt=1)
    yield store


def one_process(runs: RunStore) -> SimpleNamespace:
    """What a freshly started API has: the same database, and a hub of its own."""

    async def bring_up() -> None: ...

    return SimpleNamespace(runs=runs, hub=EventHub(), is_up=True, bring_up=bring_up)


async def test_following_a_run_goes_on_after_the_server_was_replaced(tmp_path: Path, runs: RunStore) -> None:
    paths, port = Paths(tmp_path), free_port()
    seen: list[RunEvent] = []

    async def follow() -> None:
        async with BlastClient(f"http://127.0.0.1:{port}") as client:
            seen.extend([event async for event in _noted(client)])

    noted: list[int] = []

    async def _noted(client: BlastClient) -> AsyncIterator[RunEvent]:
        async for event in client.events(RUN):
            noted.append(event.seq)
            yield event

    async with serving(one_process(runs), paths, port):
        following = asyncio.create_task(follow())
        await until(lambda: len(noted) == 2)
    await runs.append(StepStarted, RUN, step="analyse", revision=1, attempt=1)  # while nobody can be reached
    second = one_process(runs)
    async with serving(second, paths, port):
        await until(lambda: len(noted) == 3)
        await runs.append(RunFinished, RUN, outcome="approved", ms=1.0)
        await second.hub.publish()
        await asyncio.wait_for(following, 5)
    assert [event.seq for event in seen] == [1, 2, 3, 4]


async def test_a_run_that_has_ended_is_not_waited_for(tmp_path: Path, runs: RunStore) -> None:
    await runs.append(RunFinished, RUN, outcome="approved", ms=1.0)
    await runs.update(RUN, status="approved")
    port = free_port()
    async with serving(one_process(runs), Paths(tmp_path), port), BlastClient(f"http://127.0.0.1:{port}") as client:
        async with asyncio.timeout(5):
            assert [event.seq async for event in client.events(RUN)] == [1, 2, 3]
            assert [event.seq async for event in client.events(RUN, after=3)] == []


async def test_a_refusal_keeps_its_code_and_its_sentence(tmp_path: Path, runs: RunStore) -> None:
    port = free_port()
    async with serving(one_process(runs), Paths(tmp_path), port), BlastClient(f"http://127.0.0.1:{port}") as client:
        with pytest.raises(Refused) as refused:
            await client.run("nobody")
        assert (refused.value.status, refused.value.code) == (404, "not_found")
        with pytest.raises(Refused, match="nobody"):
            await anext(client.events("nobody"))


async def test_a_program_that_does_not_run_is_said_in_words() -> None:
    async with BlastClient(f"http://127.0.0.1:{free_port()}") as client:
        with pytest.raises(Unavailable, match="npm start"):
            await client.health()


@pytest.mark.parametrize("body", [b"<html>Bad gateway</html>", b"[]", b'{"error": "x"}'])
def test_an_answer_that_is_not_ours_still_gives_a_sentence(body: bytes) -> None:
    refused = _refusal(502, body)
    assert (refused.code, refused.message) == ("http_error", "The API answered with status 502.")
