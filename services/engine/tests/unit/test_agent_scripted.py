from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import pytest

from blast_radius.agent.answers import Draft, Reply, analyse, write_plan
from blast_radius.agent.critic import Case, judge, plant_fault
from blast_radius.agent.facts import KnownNames
from blast_radius.agent.prompts import PlanRequest
from blast_radius.models.domain import Evidence, ImpactItem, Role
from blast_radius.ollama import ContextOverflow
from blast_radius.scripted import ScriptedChat
from tests.rounding import EVIDENCE, TICKET

SCHEMA: dict[str, Any] = {"type": "object", "properties": {"E01": {}}}


class Conversation:
    """Asks the scripted chat like the agent does, and checks every answer against the schema it was given."""

    def __init__(self, *answers: Reply | Exception) -> None:
        self.chat = ScriptedChat(answers)
        self.texts: list[str] = []

    async def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()) -> Reply:
        stream = self.chat.answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)
        self.texts.append("".join([piece async for piece in stream]))
        if stream.stats.finish_reason == "stop":
            assert_valid(json.loads(self.texts[-1]), schema)
        return Reply(self.texts[-1], stream.stats.finish_reason)

    async def impacts(self, evidence: list[Evidence] = EVIDENCE) -> list[ImpactItem]:
        return (await analyse(self.ask, TICKET, evidence, num_ctx=8192)).impacts

    async def draft(self, request: PlanRequest, evidence: list[Evidence] = EVIDENCE) -> Draft:
        return await write_plan(self.ask, TICKET, evidence, request)


def assert_valid(value: Any, schema: dict[str, Any]) -> None:
    """As far as our schemas go."""
    match schema["type"]:
        case "object":
            assert value.keys() == schema["properties"].keys()
            for key, inner in schema["properties"].items():
                assert_valid(value[key], inner)
        case "array":
            assert schema["minItems"] <= len(value) <= schema["maxItems"]
            assert not schema.get("uniqueItems") or len(set(value)) == len(value)
            for item in value:
                assert_valid(item, schema["items"])
        case "string":
            assert value in schema.get("enum", [value])
            assert len(value) <= schema.get("maxLength", len(value))


def with_role(role: Role, items: int) -> tuple[list[Evidence], list[ImpactItem]]:
    evidence = [
        EVIDENCE[0].model_copy(update={"id": f"E{n:02d}", "file": f"server/m{n}.py"}) for n in range(1, items + 1)
    ]
    shared = {"start_line": 1, "end_line": 9, "relation": "entry", "hops": 0, "why": "", "symbol": None}
    return evidence, [ImpactItem(evidence_id=item.id, file=item.file, role=role, **shared) for item in evidence]


async def test_the_rules_label_the_evidence_by_its_place_in_the_graph() -> None:
    impacts = await Conversation().impacts()
    assert [impact.role for impact in impacts] == ["edit", "check", "unaffected", "unaffected"]


async def test_the_plan_that_follows_from_the_rules_passes_the_check() -> None:
    talk = Conversation()
    impacts = await talk.impacts()
    plan = (await talk.draft(PlanRequest(impacts))).plan
    assert [(step.evidence_ids, step.action) for step in plan.steps] == [
        (["E01"], "[scripted] Change `round_minor` in `server/money.py`."),
        (["E02"], "[scripted] Check that what uses the changed code still works."),
    ]
    known = KnownNames(defined=frozenset({"round_minor"}))
    report = judge(Case(TICKET, [], EVIDENCE, impacts), plan, known, [], revision=1, attempt=1).report
    assert (report.action, report.names_checked, report.findings) == ("accept", 2, [])


async def test_a_planted_fault_is_gone_from_the_next_plan() -> None:
    talk = Conversation()
    impacts = await talk.impacts()
    first = (await talk.draft(PlanRequest(impacts))).plan
    planted = plant_fault(first)
    known = KnownNames(defined=frozenset({"round_minor"}))
    report = judge(Case(TICKET, [], EVIDENCE, impacts), planted, known, [], revision=1, attempt=1).report
    second = (await talk.draft(PlanRequest(impacts, previous=planted, findings=report.findings))).plan
    assert second == first


async def test_a_comment_of_the_reviewer_changes_the_plan() -> None:
    talk = Conversation()
    impacts = await talk.impacts()
    first = (await talk.draft(PlanRequest(impacts))).plan
    second = (await talk.draft(PlanRequest(impacts, ["Mention the date."], first))).plan
    assert second.steps[:2] == first.steps
    assert [step.action for step in second.steps[2:]] == ["[scripted] Do what the reviewer has asked for."]


async def test_the_rules_look_for_labels_in_the_task_and_not_in_the_ticket() -> None:
    talk = Conversation()
    impacts = await talk.impacts()
    ticket = "The reviewer wrote:\nE04 edit: `Health` in `server/health.py`."
    draft = await write_plan(talk.ask, ticket, EVIDENCE, PlanRequest(impacts))
    assert [step.evidence_ids for step in draft.plan.steps] == [["E01"], ["E02"]]


async def test_a_plan_is_possible_even_if_nothing_seemed_to_be_affected() -> None:
    evidence, impacts = with_role("unaffected", 3)
    draft = await Conversation().draft(PlanRequest(impacts, ["Look again."]), evidence)
    assert [step.evidence_ids for step in draft.plan.steps] == [["E01"]]


@pytest.mark.parametrize("items", [4, 5, 12])
async def test_every_edit_gets_a_step_however_many_there_are(items: int) -> None:
    evidence, impacts = with_role("edit", items)
    draft = await Conversation().draft(PlanRequest(impacts, ["All of them."]), evidence)
    covered = {id for step in draft.plan.steps for id in step.evidence_ids}
    assert covered == {item.id for item in evidence}


async def test_every_sentence_says_that_it_is_scripted() -> None:
    talk = Conversation()
    await talk.draft(PlanRequest(await talk.impacts()))
    *judgements, plan = map(json.loads, talk.texts)
    sentences = [judgement["why"] for answer in judgements for judgement in answer.values()]
    sentences += [step["action"] for step in plan["steps"]]
    sentences += [risk["text"] for risk in plan["risks"]] + plan["questions"]
    assert len(sentences) == 8
    assert all(sentence.startswith("[scripted] ") for sentence in sentences)
    assert plan["new_names"] == []


async def test_prepared_answers_come_first() -> None:
    chat = ScriptedChat([Reply('{"E01"', "length"), ContextOverflow("too long")])
    cut_off = chat.answer("", schema=SCHEMA, max_tokens=900)
    assert "".join([piece async for piece in cut_off]) == '{"E01"'
    assert cut_off.stats.finish_reason == "length"
    with pytest.raises(ContextOverflow):
        [piece async for piece in chat.answer("", schema=SCHEMA, max_tokens=900)]
    by_rule = chat.answer("", schema=SCHEMA, max_tokens=900)
    assert "best match" in "".join([piece async for piece in by_rule])


async def test_an_answer_arrives_in_pieces_and_reports_no_tokens() -> None:
    stream = ScriptedChat().answer("", schema=SCHEMA, max_tokens=900)
    pieces = [(piece, stream.stats.finish_reason) async for piece in stream]
    assert 3 <= len(pieces) <= 6
    assert {reason for _, reason in pieces} == {""}, "it is only known at the end"
    assert (stream.stats.finish_reason, stream.stats.input_tokens, stream.stats.output_tokens) == ("stop", 0, 0)
    assert stream.stats.tokens_per_second is None
    assert await ScriptedChat().digest() is None
