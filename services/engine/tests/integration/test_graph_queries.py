"""Every Cypher statement, on the small graph described in `tests/handmade.py`."""

from __future__ import annotations

import asyncio
import math
from array import array
from collections.abc import Iterator
from typing import Any

import pytest
from neo4j import AsyncGraphDatabase

from blast_radius.errors import IngestFailed
from blast_radius.graph import queries as q
from blast_radius.graph.load import delete_snapshot, edge_weights, ensure_schema
from blast_radius.graph.store import GraphReader, GraphWriter, Query, connect, recording, wait_until_ready
from blast_radius.ingest.ir import SnapshotIR
from tests.conftest import TestServer
from tests.handmade import FILES, REPO, call, handmade, load_snapshot

pytestmark = pytest.mark.neo4j


def vectors(ir: SnapshotIR) -> list[array[float]]:
    """Distinct unit vectors; the first file points along the first axis."""
    made = []
    for i in range(len(ir.chunks)):
        angle = i / 10
        made.append(array("f", [math.cos(angle), math.sin(angle), 0.0, 0.0]))
    return made


async def _load(server: TestServer, *, delete: bool = False) -> dict[str, int]:
    async with connect(server.uri, server.password) as driver:
        assert await wait_until_ready(driver, 60)
        writer = GraphWriter(driver)
        if delete:
            await delete_snapshot(writer, REPO)
            return {}
        await ensure_schema(writer)
        ir = handmade()
        return await load_snapshot(writer, ir, vectors(ir), embedding_model="fake", embedding_digest="0")


@pytest.fixture(scope="module")
def loaded(neo4j_server: TestServer) -> Iterator[dict[str, int]]:
    """Loading builds two indexes and takes a second or two, so it happens once for the whole file."""
    yield asyncio.run(_load(neo4j_server))
    asyncio.run(_load(neo4j_server, delete=True))


@pytest.fixture
def graph(loaded: dict[str, int], writer: GraphWriter) -> GraphWriter:
    return writer


def test_load_reports_what_it_stored(loaded: dict[str, int]) -> None:
    assert loaded == {
        "files": 7,
        "symbols": 11,
        "chunks": 7,
        "CALLS": 5,
        "REFERENCES": 1,
        "IMPORTS": 6,
        "HAS_MEMBER": 2,
    }


def seeds_for(file: str, *symbols: str) -> list[dict[str, Any]]:
    return [{"file": file, "symbol": f"{REPO}::{file}::{symbol}"} for symbol in symbols]


def test_edge_weights_count_distinct_neighbours() -> None:
    weights = edge_weights([("a", "x"), ("b", "x"), ("a", "y"), ("a", "x")])
    assert weights[("a", "x")] == pytest.approx(1 / math.sqrt(2 * 2))
    assert weights[("b", "x")] == pytest.approx(1 / math.sqrt(2 * 1))
    assert weights[("a", "y")] == pytest.approx(1 / math.sqrt(1 * 2))


async def test_dependents_of_a_class_go_through_its_members(graph: GraphReader) -> None:
    query = q.expand_symbols("dependent", 2)
    rows = await graph.read(query, seeds=seeds_for("repo.py", "Repo"), decay=0.5)
    by_file = {row["file"]: row for row in rows}
    # service.create calls Repo.save (1 hop); api.post and the test call service.create (2 hops); cli is 3 away.
    assert {file: row["hops"] for file, row in by_file.items()} == {"service.py": 1, "api.py": 2, "test_service.py": 2}
    # Repo.save has one user, and create uses one thing: weight 1. create has two users.
    assert by_file["service.py"]["weight"] == pytest.approx(0.5)
    assert by_file["api.py"]["weight"] == pytest.approx(0.5 * 0.5 / math.sqrt(2))
    assert [step["symbol"] for step in by_file["api.py"]["steps"]] == ["Repo.save", "create", "post"]
    assert by_file["api.py"]["links"] == [{"via": "CALLS", "lines": [5]}, {"via": "CALLS", "lines": [6]}]
    assert by_file["api.py"]["symbols"] == ["post"]


async def test_references_count_as_use(graph: GraphReader) -> None:
    query = q.expand_symbols("dependent", 1)
    rows = await graph.read(query, seeds=seeds_for("service.py", "Base"), decay=0.5)
    assert [(row["file"], row["symbols"], row["links"]) for row in rows] == [
        ("cli.py", ["Main"], [{"via": "REFERENCES", "lines": [10]}])
    ]


async def test_dependencies_follow_the_arrows(graph: GraphReader) -> None:
    query = q.expand_symbols("dependency", 2)
    rows = await graph.read(query, seeds=seeds_for("api.py", "post"), decay=0.5)
    assert [(row["file"], row["hops"]) for row in rows] == [("service.py", 1), ("repo.py", 2)]


async def test_a_file_weighs_as_much_as_the_strongest_way_to_any_of_its_symbols(writer: GraphWriter) -> None:
    """`Main` uses `Base` directly, but shares it with two others. `main` gets to `create` in two steps of its own."""
    ir = handmade("handmade@00000000c0de")
    ir.symbol_edges += [call(f"repo.py::{name}", "service.py::Base", 7) for name in ("helper", "Repo.load")]
    try:
        await load_snapshot(writer, ir, vectors(ir), embedding_model="fake", embedding_digest="0")
        seeds = [{"file": "service.py", "symbol": f"{ir.id}::service.py::{name}"} for name in ("create", "Base")]
        rows = await writer.read(q.expand_symbols("dependent", 2), seeds=seeds, decay=1.0)
    finally:
        await delete_snapshot(writer, ir.id)
    [cli] = [row for row in rows if row["file"] == "cli.py"]
    assert [step["symbol"] for step in cli["steps"]] == ["Base", "Main"], "the shortest path is the one to show"
    assert cli["weight"] == pytest.approx(1 / math.sqrt(2)), "the direct one alone would give 1 / sqrt(3)"


async def test_import_walk_only_starts_from_imports_of_the_matched_names(graph: GraphReader) -> None:
    query = q.expand_files("dependent", 2)

    async def importers(names: list[str]) -> dict[str, int]:
        seeds = [{"file": "repo.py", "file_id": f"{REPO}::repo.py", "names": names}]
        return {row["file"]: row["hops"] for row in await graph.read(query, seeds=seeds, decay=0.5)}

    # `whole.py` imports the module itself, so it always counts. `other.py` only takes `helper`.
    assert await importers(["Repo"]) == {"service.py": 1, "whole.py": 1, "api.py": 2, "test_service.py": 2}
    assert await importers(["helper"]) == {
        "service.py": 1,
        "whole.py": 1,
        "other.py": 1,
        "api.py": 2,
        "test_service.py": 2,
    }
    assert "other.py" in await importers([])


async def test_import_walk_towards_dependencies(graph: GraphReader) -> None:
    query = q.expand_files("dependency", 2)
    seeds = [{"file": "api.py", "file_id": f"{REPO}::api.py", "names": ["post"]}]
    rows = await graph.read(query, seeds=seeds, decay=0.5)
    assert [(row["file"], row["hops"]) for row in rows] == [("service.py", 1), ("repo.py", 2)]
    assert rows[1]["steps"][0] == {"file": "api.py", "symbol": None, "kind": "file", "start_line": 1}
    assert [link["via"] for link in rows[1]["links"]] == ["IMPORTS", "IMPORTS"]


async def test_text_search_finds_words_inside_identifiers(graph: GraphReader) -> None:
    rows = await graph.read(q.lexical_search(REPO), repo=REPO, terms="invoice rounding", files=50, per_file=3)
    assert rows[0]["file"] == "repo.py"
    assert rows[0]["symbol"] == f"{REPO}::repo.py::Repo"
    assert rows[0]["position"] == 0
    assert "service.py" in {row["file"] for row in rows}, "the analyzer should reduce rounding and rounded to one stem"


async def test_index_and_exact_vector_search_agree(graph: GraphReader) -> None:
    params: dict[str, Any] = {"repo": REPO, "vector": [1.0, 0.0, 0.0, 0.0], "files": 50, "per_file": 3}
    exact = await graph.read(q.VECTOR_SEARCH_EXACT, **params)
    indexed = await graph.read(q.vector_search_index(REPO), nearest=100, **params)
    assert [row["file"] for row in exact] == FILES, "vectors turn away from the query in file order"
    assert [row["file"] for row in indexed] == [row["file"] for row in exact]
    for left, right in zip(exact, indexed, strict=True):
        assert left["score"] == pytest.approx(right["score"], abs=0.01)


async def test_known_names_tells_real_from_invented(graph: GraphReader) -> None:
    names = ["save", "service.py", "fastapi", "discounts.py", "apply_discount"]
    rows = await graph.read(q.KNOWN_NAMES, repo=REPO, names=names)
    assert {(row["name"], row["found"], row["file"]) for row in rows} == {
        ("save", "symbol", "repo.py"),
        ("service.py", "file", "service.py"),
        ("fastapi", "package", None),
    }


async def test_neighbours_of_a_symbol_and_of_a_file(graph: GraphReader) -> None:
    rows = await graph.read(q.NEIGHBOURS, repo=REPO, id=f"{REPO}::service.py::create")
    assert [(row["direction"], row["file"], row["symbol"], row["line"]) for row in rows] == [
        ("dependent", "api.py", "post", 6),
        ("dependent", "test_service.py", "test_create", 3),
        ("dependency", "repo.py", "Repo.save", 5),
    ]
    rows = await graph.read(q.NEIGHBOURS, repo=REPO, id=f"{REPO}::service.py")
    assert {(row["direction"], row["file"]) for row in rows} == {
        ("dependent", "api.py"),
        ("dependent", "test_service.py"),
        ("dependency", "repo.py"),
    }


async def test_a_second_snapshot_changes_nothing_in_the_first(graph: GraphWriter) -> None:
    async def everything() -> list[Any]:
        return [
            await graph.read(q.lexical_search(REPO), repo=REPO, terms="invoice", files=50, per_file=3),
            await graph.read(q.expand_symbols("dependent", 2), seeds=seeds_for("repo.py", "Repo"), decay=0.5),
            await graph.read(q.FILES, repo=REPO),
        ]

    before = await everything()
    other = handmade("handmade@000000000002")
    try:
        await load_snapshot(graph, other, vectors(other), embedding_model="fake", embedding_digest="0")
        assert await everything() == before
    finally:
        await delete_snapshot(graph, other.id)
    assert await everything() == before
    assert await graph.read(q.FILES, repo=other.id) == []


async def test_loading_twice_gives_the_same_graph(graph: GraphWriter, loaded: dict[str, int]) -> None:
    ir = handmade()
    assert await load_snapshot(graph, ir, vectors(ir), embedding_model="fake", embedding_digest="0") == loaded


async def test_an_edge_to_nowhere_fails_the_load_instead_of_vanishing(writer: GraphWriter) -> None:
    ir = handmade("handmade@00000000bad0")
    ir.symbol_edges.append(call("api.py::post", "gone.py::nothing", 9))
    try:
        with pytest.raises(IngestFailed, match="Only 5 of 6 calls"):
            await load_snapshot(writer, ir, vectors(ir), embedding_model="fake", embedding_digest="0")
        [row] = [row for row in await writer.read(q.LIST_SNAPSHOTS) if row["id"] == ir.id]
        assert row["ready"] is False
    finally:
        await delete_snapshot(writer, ir.id)


async def test_readers_cannot_write(reader: GraphReader) -> None:
    with pytest.raises(Exception, match=r"(?i)read access mode|writing"):
        await reader.read(Query("bad", "", "CREATE (n:Oops) RETURN n"))


async def test_recording_hides_vectors(graph: GraphReader) -> None:
    with recording() as queries:
        vector = [0.5] * 768
        with pytest.raises(Exception, match=r"(?i)dimension|vector"):
            await graph.read(q.vector_search_index(REPO), repo=REPO, vector=vector, nearest=5, files=5, per_file=1)
        await graph.read(q.FILES, repo=REPO)
    assert [query.name for query in queries] == ["files"]
    assert queries[0].rows == 7


async def test_every_query_is_valid_and_raises_no_warning(loaded: dict[str, int], neo4j_server: TestServer) -> None:
    """EXPLAIN catches misspelt labels, properties and syntax in statements that no other test runs."""
    queries = [value for value in vars(q).values() if isinstance(value, Query)]
    queries += [q.lexical_search(REPO), q.vector_search_index(REPO), q.load_chunks(REPO)]
    for relation in ("dependent", "dependency"):
        for hops in range(1, q.MAX_HOPS + 1):
            queries += [q.expand_symbols(relation, hops), q.expand_files(relation, hops)]
    params: dict[str, Any] = dict.fromkeys(
        "repo name commit ref embedding_model embedding_digest rows terms files per_file vector nearest seeds decay"
        " ids names id file limit".split()
    )
    # A driver without the app's filter: here an unknown label or relationship type is a spelling mistake.
    auth = ("neo4j", neo4j_server.password)
    warnings = []
    async with (
        AsyncGraphDatabase.driver(neo4j_server.uri, auth=auth) as strict,
        strict.session(database="neo4j") as session,
    ):
        for query in queries:
            if not query.name.startswith("schema."):
                summary = await (await session.run(f"EXPLAIN {query.cypher}", params)).consume()
                warnings += [
                    (query.name, status.status_description)
                    for status in summary.gql_status_objects
                    if status.is_notification
                ]
    assert warnings == []
