"""One case from a small history, scored with the graph described in `tests/handmade.py` in place of a real index."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from blast_radius.errors import Unavailable
from blast_radius.evals.datasets import Case, Dataset
from blast_radius.evals.judgement import Judged, judge_all
from blast_radius.evals.report import RANKERS, Outcome
from blast_radius.evals.run import measure
from blast_radius.graph.load import delete_snapshot
from blast_radius.graph.store import GraphReader, GraphWriter
from blast_radius.models.api import all_channels
from blast_radius.models.domain import Channel, SnapshotSummary
from blast_radius.retrieval.config import default_config
from blast_radius.retrieval.service import Retriever
from blast_radius.scripted import HashingEmbedder, ScriptedChat
from blast_radius.services import Services
from blast_radius.settings import Settings
from tests.handmade import FILES, handmade, load_snapshot
from tests.repositories import git, make_repository

pytestmark = pytest.mark.neo4j

REPO = "handmade-evals@000000000001"
REPORTED = "The stored invoice total is wrong after rounding"
BY_A_DEVELOPER = "Round the invoice total in create, not when it is stored"


class _Engine:
    """As much of the services as the evals use. Every commit gets the handmade graph, and is written down."""

    def __init__(self, graph: GraphReader) -> None:
        self.graph = graph
        self.settings = Settings()
        self.chat = ScriptedChat()
        self.indexed: list[str] = []

    async def retriever(self) -> Retriever:
        return Retriever(self.graph, HashingEmbedder(), default_config())

    @asynccontextmanager
    async def temporary_snapshot(self, _: Path, commit: str) -> AsyncIterator[SnapshotSummary]:
        self.indexed.append(commit)
        yield SnapshotSummary(
            id=REPO,
            name="handmade",
            commit=commit,
            ref=commit,
            files=len(FILES),
            symbols=11,
            chunks=len(FILES),
            edges={},
            sites_total=8,
            sites_resolved=6,
            embedding_model="scripted",
            index_version="1",
            indexed_at=datetime(2026, 12, 25, tzinfo=UTC),
        )


@pytest.fixture
async def engine(writer: GraphWriter, reader: GraphReader) -> AsyncIterator[_Engine]:
    ir = handmade(REPO)
    vectors = (await HashingEmbedder().documents([chunk.text for chunk in ir.chunks])).vectors
    await load_snapshot(writer, ir, vectors, embedding_model="scripted", embedding_digest="scripted")
    yield _Engine(reader)
    await delete_snapshot(writer, REPO)


@pytest.fixture
def history(tmp_path: Path) -> Path:
    """The change that is asked for is ``main~3``. Before it, `api.py` and `whole.py` were edited most."""
    answer = {"service.py": "2", "cli.py": "2", "logo.png": "2"}
    return make_repository(
        tmp_path / "shop",
        dict.fromkeys([*FILES, "logo.png"], "0"),
        {"api.py": "1", "whole.py": "1"},
        {"api.py": "1b"},
        answer,
        *({"service.py": number, "cli.py": number} for number in ("3", "4", "5")),
    )


async def _score(engine: _Engine, history: Path) -> tuple[Outcome, Outcome]:
    """The same change asked for in two ways, and one that touched nothing but a picture."""
    parent, change = git(history, "rev-parse", "main~4"), git(history, "rev-parse", "main~3")
    edited = {"cli.py": 2, "service.py": 9, "logo.png": 40}

    def dataset(name: str, ticket: str) -> Dataset:
        cases = (
            Case("T1", "", ticket, parent, change, edited),
            Case("T2", "", ticket, parent, change, {"logo.png": 1}),
        )
        return Dataset(name, name, history, "demo", "", "dev", cases)

    both = [dataset("reported", REPORTED), dataset("developer", BY_A_DEVELOPER)]
    found = await measure(cast(Services, engine), both, lambda _: None)
    [reported], [developer] = found["reported"], found["developer"]
    return reported, developer


async def test_every_ranking_is_what_the_product_shows(engine: _Engine, history: Path) -> None:
    product = await engine.retriever()
    for outcome in await _score(engine, history):
        for ranker, (channels, with_graph) in RANKERS.items():
            wanted: list[Channel] = [*channels, "graph"] if with_graph else [*channels]
            shown = await product.retrieve(REPO, outcome.case.ticket, wanted)
            assert outcome.orders[ranker] == [file.file for file in shown.ranked], ranker
        assert outcome.orders["lexical"] != outcome.orders["vector"]
        assert outcome.orders["hybrid"] != outcome.orders["hybrid+graph"]
    assert [*RANKERS["hybrid+graph"][0], "graph"] == all_channels(), "the product, when nobody switches anything off"


async def test_nothing_is_known_about_the_change_or_what_came_after_it(engine: _Engine, history: Path) -> None:
    reported, developer = await _score(engine, history)
    assert engine.indexed == [git(history, "rev-parse", "main~4")], "the commit before it, indexed once for all cases"
    others = ["cli.py", "other.py", "repo.py", "service.py", "test_service.py"]
    assert reported.orders["churn"] == developer.orders["churn"] == ["api.py", "whole.py", *others]


async def test_what_a_case_is_scored_against(engine: _Engine, history: Path) -> None:
    reported, developer = await _score(engine, history)
    assert reported.expected == {"service.py", "cli.py"}, "no ranker can return a picture"
    assert reported.files == len(FILES)
    assert reported.code == set(FILES)
    assert (reported.localized, developer.localized) == (False, True), "only one of them names a function"
    assert (reported.sites_resolved, reported.sites_total) == (6, 8)


async def test_what_can_be_reached_from_the_file_with_the_most_changes(engine: _Engine, history: Path) -> None:
    reported, _ = await _score(engine, history)
    assert reported.start == "service.py"
    assert reported.reach["dependents"] == {"api.py", "cli.py", "test_service.py"}
    assert reported.reach["dependencies"] == {"repo.py"}
    assert reported.reach["either"] == {"api.py", "cli.py", "test_service.py", "repo.py"}
    assert len(reported.reach["similar"] - {"service.py"}) == 4, "as many as the graph found"
    assert reported.reach["same_folder"] == set(FILES) - {"service.py"}


async def _judge(engine: _Engine, history: Path) -> Judged:
    edited = {"service.py": 9, "cli.py": 2}
    case = Case("T1", "", REPORTED, git(history, "rev-parse", "main~4"), None, edited)
    dataset = Dataset("shop", "shop", history, "own", "", "all", (case,))
    [judged] = (await judge_all(cast(Services, engine), [dataset], lambda _: None))["shop"]
    return judged


async def test_the_model_is_measured_with_what_the_product_would_show_it(engine: _Engine, history: Path) -> None:
    shown = (await (await engine.retriever()).retrieve(REPO, REPORTED, all_channels())).evidence
    judged = await _judge(engine, history)
    assert judged.search == [item.file in ("service.py", "cli.py") for item in shown]
    assert sorted(judged.product) == sorted(judged.search)
    assert judged.marked == [judged.search[0]], "the scripted model says yes to the first piece only"
    assert (judged.plan, judged.error) == ("at once", None)


async def test_an_answer_that_cannot_be_used_changes_nothing(engine: _Engine, history: Path) -> None:
    engine.chat.answers = [Unavailable("Ollama has stopped answering.")]
    judged = await _judge(engine, history)
    assert judged.product == judged.search
    assert (judged.marked, judged.plan, judged.error) == ([], "no plan", "Ollama has stopped answering.")
