"""What the agent learns from the graph, on the small repository described in `tests/handmade.py`.

Here it has a few things more:
repo.py      defines helper() a second time, and Repo.save calls the first one
whole.py     calls Repo.load and the second helper() at the top level
test_api.py  test_post() calls api.post
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Sequence
from typing import Any

import pytest

from blast_radius.agent import facts
from blast_radius.agent.answers import Reply, analyse, write_plan
from blast_radius.agent.brief import compose, to_markdown
from blast_radius.agent.critic import Case, plant_fault, review
from blast_radius.agent.facts import Use, direct_uses, known_names, reaching_tests
from blast_radius.agent.names import names_in
from blast_radius.agent.prompts import PROMPT_VERSION, PlanRequest
from blast_radius.graph.load import delete_snapshot, ensure_schema
from blast_radius.graph.store import GraphReader, GraphWriter, connect, recording, wait_until_ready
from blast_radius.ingest.ir import MODULE, FileIR, SnapshotIR, SymbolIR, symbol_id
from blast_radius.models.domain import Evidence, ImpactItem, Plan, PlanStep, Provenance, Role
from blast_radius.retrieval.config import default_config
from blast_radius.retrieval.service import Retriever
from blast_radius.scripted import HashingEmbedder, ScriptedChat
from tests.conftest import TestServer
from tests.handmade import call, handmade, load_snapshot

pytestmark = pytest.mark.neo4j

REPO = "handmade-facts@000000000001"


def _repository() -> SnapshotIR:
    ir = handmade(REPO)
    ir.files.append(FileIR("test_api.py", "python", "b" * 40, 20, is_test=True))
    ir.symbols += [
        SymbolIR(symbol_id("test_api.py", "test_post"), "test_api.py", "test_post", "test_post", "function", 2, 5),
        SymbolIR(symbol_id("whole.py", MODULE), "whole.py", "whole", MODULE, "module", 1, 20),
        SymbolIR("repo.py::helper#16", "repo.py", "helper", "helper", "function", 16, 19),
    ]
    ir.symbol_edges += [
        call("test_api.py::test_post", "api.py::post", 3),
        call(symbol_id("whole.py", MODULE), "repo.py::Repo.load", 7),
        call(symbol_id("whole.py", MODULE), "repo.py::helper#16", 8),
        call("repo.py::Repo.save", "repo.py::helper", 4),
    ]
    return ir


async def _load(server: TestServer, *, delete: bool = False) -> None:
    async with connect(server.uri, server.password) as driver:
        assert await wait_until_ready(driver, 60)
        writer = GraphWriter(driver)
        await delete_snapshot(writer, REPO)
        if not delete:
            await ensure_schema(writer)
            ir = _repository()
            vectors = (await HashingEmbedder().documents([chunk.text for chunk in ir.chunks])).vectors
            await load_snapshot(writer, ir, vectors, embedding_model="scripted", embedding_digest="scripted")


@pytest.fixture(scope="module", autouse=True)
def snapshot(neo4j_server: TestServer) -> Iterator[None]:
    asyncio.run(_load(neo4j_server))
    yield
    asyncio.run(_load(neo4j_server, delete=True))


def edited(file: str, symbol: str | None, id: str = "E01") -> Evidence:
    return Evidence(
        id=id,
        file=file,
        symbol=symbol,
        kind="function" if symbol else "file",
        start_line=1,
        end_line=4,
        relation="entry",
        hops=0,
        found_by=["lexical"],
        rank=1,
        path=[],
        snippet="",
    )


async def test_symbols_files_and_packages_are_known(reader: GraphReader) -> None:
    text = "`Repo.save`, the `helper` function, service.py, `fastapi.APIRouter`, `nowhere_to_be_found`, `missing.py`"
    known = await known_names(reader, REPO, names_in(text))
    assert known.defined == {"Repo", "save", "helper", "service.py"}
    assert known.packages == {"fastapi"}
    assert known.written == set()


async def test_a_word_that_is_only_written_down_somewhere_is_known(reader: GraphReader) -> None:
    text = "the `Invoice` column, the `rounded` field, the `to` field, the `voice` field, and `total`"
    known = await known_names(reader, REPO, names_in(text))
    assert known.defined == set()
    # `to` and `voice` are only parts of words. `total` may be plain English, so finding it would prove nothing.
    assert known.written == {"invoice", "rounded"}


async def test_another_snapshot_does_not_count(reader: GraphReader) -> None:
    known = await known_names(reader, "elsewhere@000000000001", names_in("`Repo`, repo.py, the `invoice` column"))
    assert not (known.defined or known.packages or known.written)


async def test_whoever_calls_a_method_uses_the_class(reader: GraphReader) -> None:
    assert await direct_uses(reader, REPO, [edited("repo.py", "Repo")]) == [
        Use("service.py", "create", (5,), "CALLS", "E01"),
        Use("service.py", None, (1,), "IMPORTS", "E01"),
        Use("whole.py", None, (7,), "CALLS", "E01"),
    ]


async def test_whoever_imports_the_class_may_use_the_method(reader: GraphReader) -> None:
    assert await direct_uses(reader, REPO, [edited("repo.py", "Repo.save")]) == [
        Use("service.py", "create", (5,), "CALLS", "E01"),
        Use("service.py", None, (1,), "IMPORTS", "E01"),
    ]


async def test_every_definition_counts_and_so_does_an_import_of_the_name(reader: GraphReader) -> None:
    uses = await direct_uses(reader, REPO, [edited("repo.py", "helper")])
    assert [(use.file, use.symbol, use.via) for use in uses] == [
        ("other.py", None, "IMPORTS"),
        ("service.py", "report", "CALLS"),
        ("service.py", None, "IMPORTS"),
        ("whole.py", None, "CALLS"),
    ]


async def test_an_import_of_a_whole_file_only_counts_when_the_whole_file_is_edited(reader: GraphReader) -> None:
    uses = await direct_uses(reader, REPO, [edited("repo.py", "Repo.save")])
    assert "whole.py" not in {use.file for use in uses}
    uses = await direct_uses(reader, REPO, [edited("repo.py", None)])
    assert [use.file for use in uses] == ["other.py", "service.py", "whole.py"]


async def test_tests_are_not_among_the_uses_but_listed_with_the_way_that_leads_there(reader: GraphReader) -> None:
    create = edited("service.py", "create", "E03")
    assert {(use.file, use.uses) for use in await direct_uses(reader, REPO, [create])} == {("api.py", "E03")}

    link, _ = await reaching_tests(reader, REPO, [create])
    assert (link.file, link.symbols, link.hops) == ("test_service.py", ["test_create"], 1)
    assert [(step.file, step.symbol, step.line, step.via) for step in link.path] == [
        ("service.py", "create", 3, None),
        ("test_service.py", "test_create", 3, "CALLS"),
    ]


async def test_tests_are_found_over_several_calls_and_the_closest_comes_first(reader: GraphReader) -> None:
    tests = await reaching_tests(reader, REPO, [edited("repo.py", "Repo.save")])
    assert [(link.file, link.hops) for link in tests] == [("test_service.py", 2), ("test_api.py", 3)]
    assert [step.symbol for step in tests[1].path] == ["Repo.save", "create", "post", "test_post"]


async def test_only_the_closest_tests_are_listed_when_there_are_many(
    reader: GraphReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(facts, "MAX_TESTS", 1)
    (link,) = await reaching_tests(reader, REPO, [edited("repo.py", "Repo.save")])
    assert link.file == "test_service.py"


async def test_without_an_edit_nothing_is_asked(reader: GraphReader) -> None:
    with recording() as queries:
        assert await direct_uses(reader, REPO, []) == []
        assert await reaching_tests(reader, REPO, []) == []
        assert (await known_names(reader, REPO, [])).defined == set()
    assert queries == []


def labelled(item: Evidence, role: Role) -> ImpactItem:
    fields = item.model_dump(include={"file", "symbol", "start_line", "end_line", "relation", "hops"})
    return ImpactItem(evidence_id=item.id, role=role, why="", **fields)


async def test_a_plan_is_checked_against_the_graph(reader: GraphReader) -> None:
    evidence = [edited("repo.py", "Repo"), edited("service.py", "create", "E02"), edited("cli.py", "main", "E03")]
    labels = [labelled(evidence[0], "edit"), labelled(evidence[1], "edit"), labelled(evidence[2], "check")]
    action = "Round the total in `Repo.save` and `Repo.archive_all`, then update missing.py."
    plan = Plan(steps=[PlanStep(n=1, action=action, evidence_ids=["E01"])], new_names=[], risks=[], questions=[])
    case = Case("Round up.", [], evidence, labels)
    result = await review(reader, REPO, case, plan, revision=1, attempt=1)

    assert [(finding.code, finding.names or finding.evidence_ids) for finding in result.report.findings] == [
        ("unknown_name", ["Repo.archive_all", "missing.py"]),
        ("unplanned_edit", ["E02"]),
        ("not_examined", ["E01", "E02"]),
    ]
    assert (result.report.names_checked, result.report.names_verified) == (3, 1)
    # Of the three files that use `Repo` or `create`, only service.py is in the evidence.
    assert (result.report.dependents_total, result.report.dependents_examined) == (3, 1)
    assert [(item.file, item.symbol, item.line, item.uses) for item in result.not_examined] == [
        ("api.py", "post", 6, "E02"),
        ("whole.py", None, 7, "E01"),
    ]

    again = await review(reader, REPO, case, plan, revision=1, attempt=2, previous=result.report)
    assert (result.report.action, again.report.action) == ("revise", "give_up"), "the same mistakes twice"


async def test_scripted_answers_lead_from_a_ticket_to_a_brief(reader: GraphReader) -> None:
    ticket = "The stored invoice total is wrong after rounding"
    chat = ScriptedChat()

    async def ask(prompt: str, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()) -> Reply:
        stream = chat.answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)
        return Reply("".join([piece async for piece in stream]), stream.stats.finish_reason)

    retriever = Retriever(reader, HashingEmbedder(), default_config())
    found = await retriever.retrieve(REPO, ticket, ["lexical", "vector", "graph"])
    analysis = await analyse(ask, ticket, found.evidence, num_ctx=8192)
    case = Case(ticket, [], analysis.evidence, analysis.impacts)

    first = plant_fault((await write_plan(ask, ticket, analysis.evidence, PlanRequest(analysis.impacts))).plan)
    sent_back = (await review(reader, REPO, case, first, revision=1, attempt=1)).report
    assert sent_back.action == "revise"
    assert [finding.injected for finding in sent_back.findings if finding.severity == "blocking"] == [True]

    request = PlanRequest(analysis.impacts, previous=first, findings=sent_back.findings)
    second = (await write_plan(ask, ticket, analysis.evidence, request)).plan
    result = await review(reader, REPO, case, second, revision=1, attempt=2, previous=sent_back)
    provenance = Provenance(
        provider=chat.provider,
        model=chat.name,
        model_digest=await chat.digest(),
        embedding_model="scripted-hashing",
        embedding_digest="scripted",
        seed=7,
        prompt_version=PROMPT_VERSION,
        retrieval_config=found.config_hash,
        snapshot=REPO,
        commit="0" * 40,
        input_tokens=0,
        output_tokens=0,
        tokens_per_second=None,
        ms=0,
    )
    brief = compose(
        run_id="run-1",
        title=ticket,
        ticket=ticket,
        impacts=analysis.impacts,
        plan=second,
        review=result,
        tests=await reaching_tests(reader, REPO, case.edited),
        provenance=provenance,
    )
    assert (brief.check_status, brief.critic.attempt, brief.unverified) == ("passed", 2, [])
    assert [(step.action, step.evidence_ids) for step in brief.plan.steps] == [
        ("[scripted] Change `Repo` in `repo.py`.", ["E01"])
    ]
    assert [link.file for link in brief.tests] == ["test_service.py", "test_api.py"]
    document = to_markdown(brief)
    assert document.startswith("**No model was used.**")
    assert "planted" not in document
