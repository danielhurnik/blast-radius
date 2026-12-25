"""The retriever end to end, on the small graph described in `tests/handmade.py`."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest

from blast_radius.errors import Invalid
from blast_radius.graph.load import delete_snapshot, ensure_schema
from blast_radius.graph.store import GraphReader, GraphWriter, connect, wait_until_ready
from blast_radius.models.domain import Channel, RetrievalResult
from blast_radius.retrieval.config import default_config
from blast_radius.retrieval.service import Retriever
from blast_radius.scripted import HashingEmbedder
from tests.conftest import TestServer
from tests.handmade import handmade, load_snapshot

pytestmark = pytest.mark.neo4j

REPO = "handmade-retrieval@000000000001"
TICKET = "The stored invoice total is wrong after rounding"


async def _load(server: TestServer, *, delete: bool = False) -> None:
    async with connect(server.uri, server.password) as driver:
        assert await wait_until_ready(driver, 60)
        writer = GraphWriter(driver)
        await delete_snapshot(writer, REPO)
        if not delete:
            await ensure_schema(writer)
            ir = handmade(REPO)
            vectors = (await HashingEmbedder().documents([chunk.text for chunk in ir.chunks])).vectors
            await load_snapshot(writer, ir, vectors, embedding_model="scripted", embedding_digest="scripted")


@pytest.fixture(scope="module")
def snapshot(neo4j_server: TestServer) -> Iterator[str]:
    asyncio.run(_load(neo4j_server))
    yield REPO
    asyncio.run(_load(neo4j_server, delete=True))


@pytest.fixture
def retriever(snapshot: str, reader: GraphReader) -> Retriever:
    return Retriever(reader, HashingEmbedder(), default_config())


ALL: list[Channel] = ["lexical", "vector", "graph"]


async def test_the_graph_adds_files_that_no_text_search_finds(retriever: Retriever) -> None:
    without = await retriever.retrieve(REPO, TICKET, ["lexical"])
    with_graph = await retriever.retrieve(REPO, TICKET, ["lexical", "graph"])
    text_only = {file.file for file in without.ranked}
    assert text_only == {"repo.py", "service.py"}
    added = {file.file: file for file in with_graph.ranked if file.file not in text_only}
    assert {"api.py", "test_service.py", "whole.py"} <= set(added)
    api = added["api.py"]
    assert api.relation == "dependent"
    assert api.found_by == ["graph"]
    assert (api.seed_score, api.hops) == (0, 1)
    assert api.graph_score > 0
    assert [(step.file, step.symbol, step.line, step.via) for step in api.path] == [
        ("service.py", "create", 3, None),
        ("api.py", "post", 6, "CALLS"),
    ]


async def test_result_is_complete_and_consistent(retriever: Retriever) -> None:
    result = await retriever.retrieve(REPO, TICKET, ALL)
    assert result.corpus_files == 7
    assert result.config_hash == default_config().hash
    assert [file.rank for file in result.ranked] == list(range(1, len(result.ranked) + 1))
    scores = [file.score for file in result.ranked]
    assert scores == sorted(scores, reverse=True)
    for file in result.ranked:
        assert file.score == pytest.approx(file.seed_score + file.graph_score)
        assert (file.hops == 0) == (file.relation == "entry") == (not file.path)
        if file.path:
            assert file.path[-1].file == file.file
            assert len(file.path) == file.hops + 1
    names = [query.name for query in result.queries]
    assert names[:2] == ["files", "chunks.count"]
    assert {"search.lexical", "search.vector_exact", "expand.symbols.dependent"} <= set(names)


async def test_evidence_never_contains_tests_and_ids_follow_the_ranking(retriever: Retriever) -> None:
    result = await retriever.retrieve(REPO, TICKET, ALL)
    assert [item.id for item in result.evidence] == [f"E{n:02d}" for n in range(1, len(result.evidence) + 1)]
    assert [item.rank for item in result.evidence] == sorted(item.rank for item in result.evidence)
    assert "test_service.py" not in {item.file for item in result.evidence}
    assert [file.file for file in result.tests] == ["test_service.py"]
    first = result.evidence[0]
    assert first.file == "repo.py"
    assert (first.symbol, first.kind) == ("Repo", "class")
    assert "invoice" in first.snippet


async def test_terms_point_into_the_ticket(retriever: Retriever) -> None:
    result = await retriever.retrieve(REPO, TICKET, ALL)
    found = {term.text: term.hits for term in result.terms}
    assert found["invoice"] == 1
    assert "wrong" not in found, "no file contains it, so the UI has nothing to underline"
    for term in result.terms:
        assert TICKET[term.start : term.end] == term.text


async def test_same_question_same_answer(retriever: Retriever) -> None:
    def comparable(result: RetrievalResult) -> str:
        return result.model_dump_json(exclude={"ms": True, "queries": {"__all__": {"ms"}}})

    answers = {comparable(await retriever.retrieve(REPO, TICKET, ALL)) for _ in range(5)}
    assert len(answers) == 1


async def test_a_ticket_without_words_and_a_graph_without_a_start(retriever: Retriever) -> None:
    result = await retriever.retrieve(REPO, "?!? ... ---", ["lexical", "graph"])
    assert (result.ranked, result.evidence, result.terms) == ([], [], [])
    with pytest.raises(Invalid, match="starting point"):
        await retriever.retrieve(REPO, TICKET, ["graph"])
