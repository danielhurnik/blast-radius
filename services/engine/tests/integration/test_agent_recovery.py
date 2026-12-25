"""A run survives the process that works on it. Whenever that process dies, the next one ends the run as if nothing had
happened."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from neo4j import AsyncDriver

from blast_radius.agent.runner import MAX_RESUMES
from blast_radius.hub import EventHub
from blast_radius.models.events import RunEvent, RunResumed, StepStarted
from tests.agent_process import DIED, DIES, FINISHES
from tests.conftest import TestServer
from tests.engine import StuckWriter, engine, indexed

pytestmark = pytest.mark.neo4j

SNAPSHOT = "handmade-recovery@000000000001"
AUDIT = ["run.created", "signoff.bounce", "signoff.approve", "run.approved"]

_DIFFERS = {"seq", "run_id", "ts", "ms", "interrupt_id", "brief_sha256", "sha256", "audit_hash"}
"""Between two runs that are otherwise the same."""


@pytest.fixture(scope="module", autouse=True)
def snapshot(neo4j_server: TestServer) -> Iterator[None]:
    with indexed(neo4j_server, SNAPSHOT):
        yield


def _comparable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _comparable(item) for key, item in value.items() if key not in _DIFFERS}
    return [_comparable(item) for item in value] if isinstance(value, list) else value


def story(events: Sequence[RunEvent]) -> list[dict[str, Any]]:
    """What the log says in the end. A step that starts again takes back what it has said before."""
    told: list[dict[str, Any]] = []
    for event in events:
        if isinstance(event, RunResumed):
            continue
        line = _comparable(event.model_dump(mode="json"))
        if isinstance(event, StepStarted) and line in told:
            del told[told.index(line) :]
        told.append(line)
    return told


class Camera(EventHub):
    """Copies the files whenever something has been saved: this is what is left if the process dies right then."""

    def __init__(self, folder: Path, album: Path) -> None:
        super().__init__()
        self._folder = folder
        self._album = album

    async def publish(self) -> None:
        self.shoot()
        await super().publish()

    def shoot(self) -> None:
        copy = self._album / f"{len(list(self._album.iterdir())):03}"
        copy.mkdir()
        for name in ("blast.db", "blast.db-wal", "checkpoints.db", "checkpoints.db-wal"):
            shutil.copy(self._folder / name, copy)


async def test_a_run_ends_the_same_wherever_the_process_dies(
    tmp_path: Path, driver: AsyncDriver, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, album = tmp_path / "undisturbed", tmp_path / "album"
    folder.mkdir()
    album.mkdir()
    camera = Camera(folder, album)

    def also_after(name: str) -> None:
        save = getattr(AsyncSqliteSaver, name)

        async def save_and_shoot(*args: Any, **kwargs: Any) -> Any:
            result = await save(*args, **kwargs)
            camera.shoot()
            return result

        monkeypatch.setattr(AsyncSqliteSaver, name, save_and_shoot)

    also_after("aput")
    also_after("aput_writes")
    async with engine(folder, driver, SNAPSHOT, hub=camera) as agent:
        run_id = await agent.start()
        assert (await agent.review(run_id)).status == "approved"
        undisturbed = story(await agent.runs.events(run_id))
    monkeypatch.undo()

    copies = sorted(album.iterdir())
    assert len(copies) > 60
    for copy in copies:
        async with engine(copy, driver, SNAPSHOT) as agent:
            await agent.runner.recover()
            assert (await agent.review(run_id)).status == "approved", copy.name
            assert story(await agent.runs.events(run_id)) == undisturbed, copy.name
            assert [entry.event for entry in reversed(await agent.audit.entries())] == AUDIT, copy.name


def _process(server: TestServer, folder: Path, what: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-W", "error", "-m", "tests.agent_process", str(folder), SNAPSHOT, what],
        cwd=Path(__file__).parents[2],
        env=os.environ | {"TEST_NEO4J_URI": server.uri, "TEST_NEO4J_PASSWORD": server.password},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("dies", DIES)
async def test_another_process_finishes_what_a_killed_one_has_begun(
    tmp_path: Path, driver: AsyncDriver, neo4j_server: TestServer, dies: str
) -> None:
    killed = _process(neo4j_server, tmp_path, dies)
    assert killed.returncode == DIED, killed.stderr
    finished = _process(neo4j_server, tmp_path, FINISHES)
    assert (finished.returncode, finished.stderr) == (0, "")
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        (run,) = await agent.runs.recent()
        assert run.status == "approved"
        assert [entry.event for entry in reversed(await agent.audit.entries())] == AUDIT


async def test_a_run_that_was_stopped_in_a_step_goes_on_there(tmp_path: Path, driver: AsyncDriver) -> None:
    chat = StuckWriter()
    async with engine(tmp_path, driver, SNAPSHOT, chat=chat) as agent:
        run_id = await agent.start()
        await chat.is_writing.wait()
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run = await agent.runs.record(run_id)
        assert (run.status, run.error) == ("running", None)
        await agent.runner.recover()
        await agent.question(run_id)
        events = await agent.runs.events(run_id)
        assert [event.step for event in events if isinstance(event, RunResumed)] == ["plan"]
        assert [event.step for event in events if isinstance(event, StepStarted)].count("analyse") == 1


async def test_a_step_that_ends_the_process_every_time_is_given_up(tmp_path: Path, driver: AsyncDriver) -> None:
    run_id = ""
    for _ in range(MAX_RESUMES + 1):
        chat = StuckWriter()
        async with engine(tmp_path, driver, SNAPSHOT, chat=chat) as agent:
            if run_id:
                await agent.runner.recover()
            else:
                run_id = await agent.start()
            await chat.is_writing.wait()
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        await agent.runner.recover()
        run = await agent.runner.wait(run_id)
        assert run.status == "failed"
        assert run.error is not None and "3 times" in run.error and "'Plan'" in run.error


async def test_a_run_that_was_being_cancelled_is_not_continued(tmp_path: Path, driver: AsyncDriver) -> None:
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        run_id = await agent.start()
        await agent.question(run_id)
        await agent.runs.update(run_id, cancel_asked=True, pending=None)
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        await agent.runner.recover()
        assert (await agent.runner.wait(run_id)).status == "cancelled"


async def test_a_run_of_another_model_ends_and_the_others_go_on(tmp_path: Path, driver: AsyncDriver) -> None:
    chat = StuckWriter()
    async with engine(tmp_path, driver, SNAPSHOT, chat=chat) as agent:
        old, new = await agent.start(), await agent.start()
        await chat.is_writing.wait()
        await agent.runs._db.execute("UPDATE runs SET model = 'another' WHERE id = ?", (old,))
    async with engine(tmp_path, driver, SNAPSHOT) as agent:
        await agent.runner.recover()
        ended = await agent.runner.wait(old)
        assert ended.status == "failed"
        assert ended.error is not None and "was started with another" in ended.error
        assert (await agent.review(new)).status == "approved"
