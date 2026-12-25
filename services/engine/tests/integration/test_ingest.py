"""From a git repository to Neo4j and back, with the scripted embedding model."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path

import pytest

from blast_radius.errors import Conflict, IngestFailed, Invalid, NotFound, Unavailable
from blast_radius.gate import ModelGate
from blast_radius.graph.load import delete_snapshot
from blast_radius.graph.store import GraphReader, GraphWriter, Query, Row
from blast_radius.hub import EventHub
from blast_radius.ingest.gitsource import GitRepository
from blast_radius.ingest.pipeline import Pipeline
from blast_radius.ingest.service import IngestService
from blast_radius.models.domain import IngestRun, SnapshotSummary
from blast_radius.retrieval.embedder import Embedder, EmbedResult, Progress
from blast_radius.scripted import HashingEmbedder
from blast_radius.settings import Settings
from blast_radius.storage.db import Database
from blast_radius.storage.snapshots import SnapshotStore
from tests.conftest import ROOT
from tests.repositories import add_commits, make_repository

SHOP = {
    "shop/__init__.py": "",
    "shop/money.py": "def round_minor(value):\n    return int(value)\n",
    "shop/till.py": "from shop.money import round_minor\n\ndef total():\n    return round_minor(1.5)\n",
    "README.md": "# Shop\n\nRounds money.\n",
    ".env": "SECRET=1\n",
}


# -- the demo repository --------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def demo_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The starting point of the demo repository, before any of its tickets."""
    folder = tmp_path_factory.mktemp("demo") / "ledger"
    build = ROOT / "fixtures" / "ledger" / "build.py"
    subprocess.run([sys.executable, "-X", "utf8", build, "build", folder, "--at", "c008"], check=True, timeout=60)
    return folder


async def index(writer: GraphWriter, path: Path, snapshot: str, embedder: Embedder | None = None) -> SnapshotSummary:
    commit = await (await GitRepository.open(str(path))).resolve("HEAD")
    pipeline = Pipeline(writer, embedder or HashingEmbedder(), Settings(), ModelGate())
    return await pipeline.run(path, commit, snapshot=snapshot, name=snapshot.partition("@")[0], ref="HEAD")


async def test_facts_of_the_demo_repository_that_were_checked_by_hand(
    writer: GraphWriter, reader: GraphReader, demo_base: Path
) -> None:
    repo = "ingest-demo@1"

    async def users(kind: str, file: str, name: str) -> set[str]:
        rows = await _ask(
            reader,
            f"MATCH (u:Symbol {{repo: $repo}})-[:{kind}]->(:Symbol {{repo: $repo, file: $file, qualname: $name}})"
            " RETURN u.file + ' ' + u.qualname AS user",
            repo=repo,
            file=file,
            name=name,
        )
        return {row["user"] for row in rows}

    try:
        summary = await index(writer, demo_base, repo)
        assert await users("CALLS", "server/larkspur/money.py", "round_minor") == {
            "server/larkspur/services/fees.py compute",
            "server/larkspur/services/fx.py convert",
            "server/larkspur/services/payouts.py quote",
            "server/larkspur/services/statements.py build",
            "server/tests/test_money.py RoundMinorTest.test_nearest_whole_unit",
            "server/tests/test_money.py RoundMinorTest.test_result_is_an_integer",
        }
        importers = await _ask(
            reader,
            "MATCH (f:File {repo: $repo})-[r:IMPORTS]->(:File {repo: $repo, path: 'server/larkspur/money.py'})"
            " WHERE NOT f.is_test RETURN f.path AS path, r.names AS names",
            repo=repo,
        )
        assert {row["path"]: row["names"] for row in importers}["server/larkspur/services/fees.py"] == ["round_minor"]
        used = await _ask(
            reader,
            "MATCH (:Symbol {repo: $repo, qualname: 'PayoutsPage'})-[:REFERENCES]->(c:Symbol {kind: 'component'})"
            " RETURN c.name AS name",
            repo=repo,
        )
        assert {"Amount", "DataTable", "Dialog", "ErrorNotice", "PayoutForm"} <= {row["name"] for row in used}
        assert "console/src/api/payouts.ts listPayouts" in await users("CALLS", "console/src/api/client.ts", "http.get")
        assert "console/src/pages/PayoutsPage.tsx PayoutsPage" in await users(
            "CALLS", "console/src/api/payouts.ts", "listPayouts"
        )
        assert summary.sites_resolved / summary.sites_total > 0.9
    finally:
        await delete_snapshot(writer, repo)


async def test_two_passes_over_a_commit_store_the_same(
    writer: GraphWriter, reader: GraphReader, tmp_path: Path
) -> None:
    shop = make_repository(tmp_path / "shop", SHOP)
    seen = []
    for _ in range(2):
        summary = await index(writer, shop, "ingest-twice@1")
        nodes = await _ask(reader, "MATCH (n {repo: $repo}) RETURN properties(n) AS n ORDER BY n.id", repo=summary.id)
        links = await _ask(
            reader,
            "MATCH (a {repo: $repo})-[r]->(b) RETURN a.id AS a, type(r) AS t, properties(r) AS r, b.id AS b"
            " ORDER BY a, t, b",
            repo=summary.id,
        )
        seen.append((nodes, links, summary.model_dump(exclude={"indexed_at"})))
    await delete_snapshot(writer, "ingest-twice@1")
    assert seen[0] == seen[1]
    assert seen[0][0]


async def _ask(reader: GraphReader, cypher: str, **values: object) -> list[Row]:
    return await reader.read(Query("test", "Look at what was stored.", cypher), **values)


# -- the service ----------------------------------------------------------------------------------------------------


class Bench:
    """A service with a database of its own. Its embedding model can be held, or made to fail."""

    def __init__(self, writer: GraphWriter, db: Database) -> None:
        self.model: Embedder = HashingEmbedder()
        self.hub = EventHub()
        self.store = SnapshotStore(db)
        self.service = IngestService(
            writer=writer,
            snapshots=self.store,
            embedder=self.embedder,
            settings=Settings(),
            gate=ModelGate(),
            hub=self.hub,
        )

    async def embedder(self) -> Embedder:
        return self.model

    async def until(self, ingest: str, *statuses: str) -> IngestRun:
        async with asyncio.timeout(30):
            while True:
                seen = self.hub.version
                run = await self.store.ingest(ingest)
                if run.status in statuses:
                    return run
                await self.hub.wait(seen, 5)

    async def index(self, path: Path, ref: str = "HEAD") -> IngestRun:
        return await self.until((await self.service.start(str(path), ref)).id, "done", "failed")


class Held(HashingEmbedder):
    """Waits before every batch until it is let go."""

    def __init__(self, then: Callable[[], None] = lambda: None) -> None:
        super().__init__()
        self.reached, self.go = asyncio.Event(), asyncio.Event()
        self._then = then

    async def documents(self, texts: Sequence[str], progress: Progress | None = None) -> EmbedResult:
        self.reached.set()
        await self.go.wait()
        self._then()
        return await super().documents(texts, progress)


@pytest.fixture
async def bench(writer: GraphWriter, reader: GraphReader, tmp_path: Path) -> AsyncIterator[Bench]:
    db = await Database.open(tmp_path / "test.sqlite")
    bench = Bench(writer, db)
    yield bench
    await bench.service.close()
    for row in await _ask(reader, "MATCH (s:Snapshot) WHERE s.id STARTS WITH 'ingest-' RETURN s.id AS id"):
        await delete_snapshot(writer, row["id"])
    await db.close()


async def stored(reader: GraphReader) -> dict[str, bool]:
    rows = await _ask(reader, "MATCH (s:Snapshot) WHERE s.id STARTS WITH 'ingest-' RETURN s.id AS id, s.ready AS ready")
    return {row["id"]: row["ready"] for row in rows}


async def test_a_repository_is_indexed_and_listed(bench: Bench, reader: GraphReader, tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    begun = await bench.service.start(str(shop))
    assert begun.status == "pending"
    run = await bench.until(begun.id, "done", "failed")
    assert (run.status, run.error) == ("done", None)
    assert all(step.status == "done" and step.ms is not None for step in run.steps)
    assert run.steps[0].counts == {"files": 4, "secrets_masked": 0, "left_out_secret": 1}
    (summary,) = await bench.store.all()
    assert (summary.id, summary.name) == (run.snapshot, "ingest-shop")
    assert await bench.store.root_path(summary.id) == shop
    assert await stored(reader) == {summary.id: True}


async def test_the_same_commit_is_not_indexed_again(bench: Bench, tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    first = await bench.index(shop)
    again = await bench.service.start(str(shop), "main")
    assert (again.status, again.snapshot) == ("done", first.snapshot)
    add_commits(shop, {"shop/new.py": "x = 1\n"})
    assert (await bench.index(shop)).snapshot != first.snapshot
    assert len(await bench.store.all()) == 2


async def test_asking_twice_at_once_starts_one_pass(bench: Bench, tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    one, two = await asyncio.gather(bench.service.start(str(shop)), bench.service.start(str(shop)))
    assert one.id == two.id
    await bench.until(one.id, "done")


async def test_two_repositories_with_the_same_name_stay_apart(bench: Bench, tmp_path: Path) -> None:
    here = make_repository(tmp_path / "a" / "ingest-shop", SHOP)
    there = make_repository(tmp_path / "b" / "ingest-shop", SHOP)
    one, two = await bench.index(here), await bench.index(there)
    assert one.commit == two.commit
    assert one.snapshot != two.snapshot
    assert two.name.startswith("ingest-shop-")
    assert (await bench.service.start(str(there))).snapshot == two.snapshot


async def test_a_pass_that_fails_says_why_and_leaves_nothing(bench: Bench, reader: GraphReader, tmp_path: Path) -> None:
    def fail() -> None:
        raise Unavailable("Ollama has stopped answering.")

    held = Held(fail)
    held.go.set()
    bench.model = held
    run = await bench.index(make_repository(tmp_path / "ingest-shop", SHOP))
    assert (run.status, run.error) == ("failed", "Ollama has stopped answering.")
    assert {step.name: step.status for step in run.steps}["embed"] == "failed"
    assert await bench.store.all() == []
    assert await stored(reader) == {}


async def test_an_index_that_does_not_match_is_taken_away_with_the_old_one(
    bench: Bench, reader: GraphReader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    await bench.index(shop)

    async def refuse(*_: object) -> None:
        raise IngestFailed("The graph does not match the parsed code.")

    monkeypatch.setattr("blast_radius.ingest.pipeline.finish_snapshot", refuse)
    changed = HashingEmbedder()
    changed.digest = "another model"
    bench.model = changed
    assert (await bench.index(shop)).error == "The graph does not match the parsed code."
    assert (await bench.store.all(), await stored(reader)) == ([], {})


async def test_a_repository_without_anything_to_index_is_refused_in_words(bench: Bench, tmp_path: Path) -> None:
    run = await bench.index(make_repository(tmp_path / "ingest-empty", {".env": "A=1\n"}))
    assert run.status == "failed"
    assert run.error is not None and run.error.startswith("There is nothing to index")
    blank = await bench.index(make_repository(tmp_path / "ingest-blank", {"a.py": "", "b.txt": "\n"}))
    assert blank.error is not None and "are empty" in blank.error


async def test_stopping_the_program_marks_what_was_running(bench: Bench, reader: GraphReader, tmp_path: Path) -> None:
    held = Held()
    bench.model = held
    first = await bench.service.start(str(make_repository(tmp_path / "ingest-one", SHOP)))
    second = await bench.service.start(str(make_repository(tmp_path / "ingest-two", SHOP)))
    await held.reached.wait()
    assert (await bench.store.ingest(second.id)).status == "pending"
    await bench.service.close()
    for ingest in (first, second):
        run = await bench.store.ingest(ingest.id)
        assert run.status == "failed"
        assert run.error is not None and "Start it again" in run.error
    assert await stored(reader) == {}


async def test_what_a_killed_program_left_is_marked_and_nothing_else(bench: Bench, tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    done = await bench.index(shop)
    lost = done.model_copy(update={"id": "0" * 32, "status": "running"})
    lost.steps[4].status = "running"
    await bench.store.save_ingest(lost)
    held = Held()
    bench.model = held
    add_commits(shop, {"shop/new.py": "x = 1\n"})
    running = await bench.service.start(str(shop))
    await held.reached.wait()
    await bench.service.recover()
    assert (await bench.store.ingest(lost.id)).status == "failed"
    assert (await bench.store.ingest(done.id)).status == "done"
    held.go.set()
    assert (await bench.until(running.id, "done", "failed")).status == "done"


async def test_an_index_can_be_removed_but_not_while_it_is_made(
    bench: Bench, reader: GraphReader, tmp_path: Path
) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    run = await bench.index(shop)
    await bench.service.remove(run.snapshot)
    assert (await bench.store.all(), await stored(reader)) == ([], {})
    with pytest.raises(NotFound):
        await bench.service.remove(run.snapshot)

    # An older index of the same commit is made anew because the model has changed.
    await bench.index(shop)
    held = Held()
    held.digest = "another model"
    bench.model = held
    again = await bench.service.start(str(shop))
    await held.reached.wait()
    assert await stored(reader) == {run.snapshot: True}  # the old one is there until the new one can take its place
    with pytest.raises(Conflict):
        await bench.service.remove(run.snapshot)
    held.go.set()
    assert (await bench.until(again.id, "done", "failed")).status == "done"


async def test_a_wrong_path_or_name_is_refused_before_anything_starts(bench: Bench, tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "ingest-shop", SHOP)
    for path, ref in ((str(tmp_path / "nowhere"), "HEAD"), (str(shop), "no-such-branch"), (str(shop), "--all")):
        with pytest.raises(Invalid):
            await bench.service.start(path, ref)
    assert await bench.store.latest_ingest() is None
