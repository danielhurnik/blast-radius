from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

import pytest

from blast_radius.agent.answers import MAX_EDITS, Reply, analyse, judgement_of, tidy, write_plan
from blast_radius.agent.critic import Case, judge, plant_fault
from blast_radius.agent.facts import KnownNames
from blast_radius.agent.prompts import PROMPT_VERSION, PlanRequest
from blast_radius.canonical import sha256_of
from blast_radius.errors import ModelOutputInvalid
from blast_radius.models.domain import Evidence, ImpactItem, PathStep, Plan
from blast_radius.ollama import ContextOverflow
from tests.rounding import EVIDENCE, GOOD_PLAN, TICKET, impacts

TOO_LONG = ContextOverflow("the input length exceeds the context length")
CUT_OFF = Reply('{"steps": [', "length")


class Model:
    """Gives prepared answers in order and remembers what it was asked."""

    def __init__(self, *answers: Reply | Exception | dict[str, Any]) -> None:
        self._answers = list(answers)
        self.prompts: list[str] = []
        self.schemas: list[dict[str, Any]] = []
        self.limits: list[int] = []
        self.choices: list[Sequence[str]] = []

    async def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()) -> Reply:
        self.prompts.append(prompt)
        self.schemas.append(schema)
        self.limits.append(max_tokens)
        self.choices.append(choices)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, Reply) else Reply(json.dumps(answer), "stop")


def judged(id: str, change: str = "yes", certainty: float = 0.0) -> Reply:
    """An answer to the question about one piece. A yes is ``certainty`` likelier than a no, as a logarithm."""
    text = json.dumps({id: {"why": f"Reason for {id}.", "change": change}})
    return Reply(text, "stop", {"yes": certainty - 9, "no": -9.0})


def usual() -> list[Reply]:
    """The answers that lead to the roles of the sample case."""
    return [judged("E01"), judged("E02", "no"), judged("E03"), judged("E04", "no")]


def planned(*steps: tuple[str, str], **others: Any) -> dict[str, Any]:
    """An answer to the plan. Steps are written as ``("E01 E02", "What to do")``."""
    answer = {"steps": [{"targets": ids.split(), "action": action} for ids, action in steps]}
    return answer | {"new_names": [], "risks": [], "questions": []} | others


async def analysis(model: Model, evidence: Sequence[Evidence] = tuple(EVIDENCE)) -> list[ImpactItem]:
    return (await analyse(model.ask, TICKET, evidence, num_ctx=8192)).impacts


async def roles(*answers: Reply, evidence: Sequence[Evidence] = tuple(EVIDENCE)) -> dict[str, str]:
    return {item.evidence_id: item.role for item in await analysis(Model(*answers), evidence)}


async def notes(*answers: Reply, evidence: Sequence[Evidence] = tuple(EVIDENCE)) -> dict[str, str]:
    return {item.evidence_id: item.note for item in await analysis(Model(*answers), evidence) if item.note}


def path_from(item: Evidence) -> list[PathStep]:
    """How the graph got from a piece to ``compute``, which calls it."""
    start = EVIDENCE[1].path[0].model_copy(update={"file": item.file, "symbol": item.symbol})
    return [start, EVIDENCE[1].path[1]]


def pieces(amount: int) -> list[Evidence]:
    """Unconnected ones, in the order of the search."""
    return [EVIDENCE[0].model_copy(update={"id": f"E{n:02d}", "file": f"server/m{n}.py"}) for n in range(1, amount + 1)]


async def draft(model: Model, request: PlanRequest | None = None) -> Plan:
    return (await write_plan(model.ask, TICKET, EVIDENCE, request or PlanRequest(impacts()))).plan


def material(prompt: str) -> str:
    """The part before the task."""
    return prompt.partition("YOUR TASK")[0]


# -- one question for every piece --------------------------------------------------------------------------------------


async def test_the_model_sees_one_piece_at_a_time() -> None:
    model = Model(*usual())
    result = await analyse(model.ask, TICKET, EVIDENCE, num_ctx=8192)
    assert result.evidence == EVIDENCE
    assert len(model.prompts) == 4
    for item, prompt in zip(EVIDENCE, model.prompts, strict=True):
        assert TICKET in prompt
        assert [other.id for other in EVIDENCE if other.snippet in prompt] == [item.id]
    assert model.choices == [("yes", "no")] * 4


async def test_the_reason_comes_before_the_verdict() -> None:
    model = Model(*usual())
    await analysis(model)
    for item, schema in zip(EVIDENCE, model.schemas, strict=True):
        assert schema["required"] == [item.id]
        answer = schema["properties"][item.id]
        assert list(answer["properties"]) == answer["required"] == ["why", "change"]
        assert answer["additionalProperties"] is schema["additionalProperties"] is False
        assert answer["properties"]["why"]["maxLength"] == 140
        assert answer["properties"]["change"]["enum"] == ["yes", "no"]


async def test_certainty_is_how_much_likelier_yes_was_than_no() -> None:
    async def certainty(likelihood: dict[str, float], change: str = "yes") -> float:
        reply = Reply(json.dumps({"E01": {"why": "", "change": change}}), "stop", likelihood)
        return (await judgement_of(EVIDENCE[0], Model(reply).ask, TICKET, EVIDENCE)).certainty

    assert await certainty({"yes": -0.5, "no": -3.0}) == 2.5
    assert await certainty({"yes": -4.0, "no": -1.0}) == -3.0
    assert await certainty({}) > 0 > await certainty({}, "no"), "scripted answers only have the word itself"


async def test_when_the_search_found_nothing_the_model_is_not_asked() -> None:
    model = Model()
    assert await analysis(model, []) == []
    assert model.prompts == []


async def test_what_could_not_be_shown_later_is_not_judged_either() -> None:
    large = [item.model_copy(update={"snippet": "x" * 1_500}) for item in EVIDENCE]
    model = Model(*usual()[:3])
    result = await analyse(model.ask, TICKET, large, num_ctx=6000)
    assert result.evidence == large[:3]
    assert [item.evidence_id for item in result.impacts] == ["E01", "E02", "E03"]


async def test_a_ticket_that_never_fits_says_what_to_do() -> None:
    with pytest.raises(ContextOverflow, match="Shorten the ticket, or raise BLAST_NUM_CTX"):
        await analysis(Model(TOO_LONG))


@pytest.mark.parametrize(
    ("answer", "complaint"),
    [
        (Reply('{"E01": {"why": "It rou', "length"), r"did not finish its judgement of E01.*BLAST_CHAT_MODEL"),
        (judged("E02"), r"was asked about E01, but its answer is about something else"),
        (judged("E01", "maybe"), r"judgement of E01 could not be read \(E01\.change: "),
        (Reply("I cannot help with that.", "stop"), r"judgement of E01 could not be read \("),
    ],
)
async def test_an_unusable_judgement_is_refused(answer: Reply, complaint: str) -> None:
    with pytest.raises(ModelOutputInvalid, match=complaint):
        await analysis(Model(answer))


# -- from judgements to roles -----------------------------------------------------------------------------------------


async def test_every_piece_gets_a_role() -> None:
    expected = impacts()
    expected[1] = expected[1].model_copy(update={"note": "It uses `round_minor` (E01), which may change."})
    assert await analysis(Model(*usual())) == expected


async def test_only_the_first_few_are_edits_and_the_other_yeses_are_checked() -> None:
    answers = [judged(item.id) for item in pieces(6)]
    assert await roles(*answers, evidence=pieces(6)) == {
        **dict.fromkeys(["E01", "E02", "E03"], "edit"),
        **dict.fromkeys(["E04", "E05", "E06"], "check"),
    }
    assert MAX_EDITS == 3
    assert (await notes(*answers, evidence=pieces(6)))["E04"] == (
        "The model would change this too, but other pieces are more likely."
    )


async def test_the_model_and_the_search_choose_the_edits_together() -> None:
    # The search alone would take the first three, the model alone E04, E03 and E05.
    certain = {"E01": 1, "E02": 2, "E03": 8, "E04": 9, "E05": 3}
    answers = [judged(id, certainty=value) for id, value in certain.items()]
    assert await roles(*answers, evidence=pieces(5)) == {
        **dict.fromkeys(["E01", "E03", "E04"], "edit"),
        **dict.fromkeys(["E02", "E05"], "check"),
    }


async def test_a_no_is_never_an_edit_however_early_the_search_had_it() -> None:
    answers = [judged("E01", "no", 9.0), *(judged(item.id) for item in pieces(5)[1:])]
    assert await roles(*answers, evidence=pieces(5)) == {
        "E01": "unaffected",
        **dict.fromkeys(["E02", "E03", "E04"], "edit"),
        "E05": "check",
    }


async def test_what_the_graph_knows_about_a_piece_to_check_comes_before_what_the_model_says() -> None:
    more = [*pieces(4), EVIDENCE[1].model_copy(update={"id": "E05", "path": path_from(pieces(1)[0])})]
    answers = [judged(item.id) for item in more]
    assert await notes(*answers, evidence=more) == {
        "E04": "The model would change this too, but other pieces are more likely.",
        "E05": "It uses `round_minor` (E01), which may change.",
    }


async def test_the_graph_says_what_to_check_when_the_model_does_not() -> None:
    assert await notes(*usual()) == {"E02": "It uses `round_minor` (E01), which may change."}
    nothing_changes = [judged(item.id, "no") for item in EVIDENCE]
    assert set((await roles(*nothing_changes)).values()) == {"unaffected"}


async def test_what_the_changed_code_uses_need_not_be_checked() -> None:
    evidence = [EVIDENCE[0], EVIDENCE[1].model_copy(update={"relation": "dependency"}), *EVIDENCE[2:]]
    assert (await roles(*usual(), evidence=evidence))["E02"] == "unaffected"


async def test_an_edit_that_only_uses_another_edit_gets_a_note() -> None:
    answers = [judged("E01"), judged("E02"), *usual()[2:]]
    assert (await roles(*answers))["E02"] == "edit"
    assert await notes(*answers) == {
        "E02": "It was found because it uses `round_minor` (E01), which may change. It may not need an edit itself."
    }
    assert await notes(judged("E01", "no"), *answers[1:]) == {}, "what it uses does not change"
    also_found_by_words = [
        EVIDENCE[0],
        EVIDENCE[1].model_copy(update={"found_by": ["lexical", "graph"]}),
        *EVIDENCE[2:],
    ]
    assert await notes(*answers, evidence=also_found_by_words) == {}


async def test_a_class_does_not_use_itself() -> None:
    inside = [
        step.model_copy(update={"file": "server/fees.py", "symbol": name})
        for step, name in zip(EVIDENCE[1].path, ("Fees.rate", "Fees.compute"), strict=True)
    ]
    fees = EVIDENCE[1].model_copy(update={"symbol": "Fees", "kind": "class", "path": [EVIDENCE[1].path[0], *inside]})
    answers = [judged("E01"), judged("E02"), *usual()[2:]]
    assert await notes(*answers, evidence=[EVIDENCE[0], fees, *EVIDENCE[2:]]) == {}


async def test_a_note_names_the_file_when_the_edit_is_about_a_whole_file() -> None:
    whole = EVIDENCE[0].model_copy(update={"symbol": None, "kind": "file"})
    path = [step.model_copy(update={"symbol": None}) for step in EVIDENCE[1].path]
    evidence = [whole, EVIDENCE[1].model_copy(update={"path": path}), *EVIDENCE[2:]]
    assert await notes(*usual(), evidence=evidence) == {"E02": "It uses `server/money.py` (E01), which may change."}


# -- the plan ---------------------------------------------------------------------------------------------------------


async def test_the_answer_becomes_a_plan_with_numbered_steps() -> None:
    answer = planned(
        ("E01", "Round half a cent up in `round_half_up`."),
        ("E03 E02", "State the new rule."),
        new_names=[{"name": "round_half_up", "purpose": "The new rule."}],
        risks=[{"evidence": "E02", "text": "Fees may grow."}],
        questions=["From which day on?"],
    )
    result = await draft(Model(answer))
    assert [(step.n, step.evidence_ids, step.action) for step in result.steps] == [
        (1, ["E01"], "Round half a cent up in `round_half_up`."),
        (2, ["E03", "E02"], "State the new rule."),
    ]
    assert [(new.name, new.purpose) for new in result.new_names] == [("round_half_up", "The new rule.")]
    assert [(risk.evidence_id, risk.text) for risk in result.risks] == [("E02", "Fees may grow.")]
    assert result.questions == ["From which day on?"]


async def test_a_plan_can_only_be_about_what_may_be_affected() -> None:
    model = Model(planned(("E01", "Round up.")), planned(("E04", "Report it.")))
    await draft(model)
    await draft(model, PlanRequest(impacts(), ["Look at Health."], GOOD_PLAN))
    affected, everything = ["E01", "E02", "E03"], ["E01", "E02", "E03", "E04"]
    for prompt, schema, ids in zip(model.prompts, model.schemas, (affected, everything), strict=True):
        assert [item.id for item in EVIDENCE if item.snippet in prompt] == ids
        steps = schema["properties"]["steps"]
        assert (steps["minItems"], steps["maxItems"]) == (1, 6)
        targets = steps["items"]["properties"]["targets"]
        assert (targets["minItems"], targets["maxItems"], targets["uniqueItems"]) == (1, 3, True)
        assert targets["items"]["enum"] == ids
        assert schema["properties"]["risks"]["items"]["properties"]["evidence"]["enum"] == ids


async def test_when_nothing_is_affected_the_model_is_not_asked() -> None:
    model = Model()
    request = PlanRequest(impacts(E01="unaffected", E02="unaffected", E03="unaffected"))
    assert await draft(model, request) == Plan(steps=[], new_names=[], risks=[], questions=[])
    assert model.prompts == []


async def test_a_plan_that_was_cut_off_is_asked_for_with_fewer_steps() -> None:
    model = Model(Reply('{"steps": [', "length"), planned(("E01", "Round up.")))
    assert len((await draft(model)).steps) == 1
    assert [schema["properties"]["steps"]["maxItems"] for schema in model.schemas] == [6, 3]
    assert "1. Write 1 to 3 steps." in model.prompts[1]


async def test_a_plan_that_is_cut_off_again_ends_the_run() -> None:
    with pytest.raises(ModelOutputInvalid, match=r"did not finish its plan.*3 steps"):
        await draft(Model(*[Reply('{"steps": [', "length")] * 2))


async def test_a_plan_without_trouble_leaves_the_evidence_alone() -> None:
    result = await write_plan(Model(planned(("E01", "Round up."))).ask, TICKET, EVIDENCE, PlanRequest(impacts()))
    assert result.evidence == EVIDENCE


async def test_a_plan_that_never_fits_says_what_to_do() -> None:
    model = Model(*[TOO_LONG] * 3)
    with pytest.raises(ContextOverflow, match="Shorten the ticket, or raise BLAST_NUM_CTX"):
        await draft(model)
    assert len(model.prompts) == 3


async def test_a_plan_keeps_the_label_of_a_piece_that_did_not_fit() -> None:
    model = Model(TOO_LONG, TOO_LONG, planned(("E03", "State the new rule.")))
    result = await write_plan(model.ask, TICKET, EVIDENCE, PlanRequest(impacts()))
    assert [item.id for item in result.evidence] == ["E01", "E04"], "E04 was not needed, so it cannot be missing"
    assert "Half a cent is always dropped." not in model.prompts[-1]
    assert "E03 edit: `docs/rounding.md`." in model.prompts[-1]


async def test_empty_and_repeated_entries_are_dropped() -> None:
    answer = planned(
        ("E01", " "),
        ("E03 E03 E01", "State the new rule."),
        new_names=[{"name": "", "purpose": "x"}, {"name": "`limit`", "purpose": ""}, {"name": "limit", "purpose": ""}],
        risks=[{"evidence": "E02", "text": "-"}],
        questions=["", "From which day on?", "From which day on?"],
    )
    result = await draft(Model(answer))
    assert [(step.n, step.evidence_ids) for step in result.steps] == [(1, ["E03", "E01"])]
    assert [new.name for new in result.new_names] == ["limit"]
    assert result.risks == []
    assert result.questions == ["From which day on?"]


@pytest.mark.parametrize(
    ("answer", "complaint"),
    [
        (planned(("E04", "Report it.")), r"evidence that it was not given \(E04\)"),
        (planned(risks=[{"evidence": "E09", "text": "x"}]), r"evidence that it was not given \(E09\)"),
        (planned(("", "Round up.")), r"plan could not be read \(steps\.0\.targets: "),
        ({"steps": []}, r"plan could not be read \(new_names: "),
        (Reply("", "stop"), r"plan could not be read \("),
    ],
)
async def test_an_unusable_plan_is_refused(answer: Reply | dict[str, Any], complaint: str) -> None:
    with pytest.raises(ModelOutputInvalid, match=complaint):
        await draft(Model(answer))


# -- strings ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "tidied"),
    [
        ("Round  half\n a cent up. ", "Round half a cent up."),
        ("Short and without a full stop", "Short and without a full stop"),
        ("Round half a cent up in the whole prog", "Round half a cent up in the whole…"),
        ("Round half a cent up, in `round_minor(v", "Round half a cent up, in…"),
        ("Round a cent in `round_minor(value, lim", "Round a cent in…"),
        ("Round half a cent up (see the notes, th", "Round half a cent up (see the notes…"),
        ("Round half a cent up in all the modules.", "Round half a cent up in all the modules."),
        ("Round half a cent up in the whole word ", "Round half a cent up in the whole word…"),
        ("Roundhalfacentupinthewholeprogrammewitho", "Roundhalfacentupinthewholeprogrammewitho…"),
        ("`roundhalfacentupinthewholeprogrammewitho", ""),
        ("Round up in `round_minor.", "Round up in round_minor."),
        ("Change `a` and `b", "Change `a` and b"),
        ("...", ""),
        ("", ""),
    ],
)
def test_a_string_becomes_one_clean_line(text: str, tidied: str) -> None:
    assert tidy(text, 38) == tidied


async def test_strings_are_cut_where_the_schema_cuts_them() -> None:
    words = "word " * 50
    cut_off = Reply(json.dumps({"E01": {"why": words[:140], "change": "yes"}}), "stop")
    assert re.fullmatch(r"(word )+word…", (await analysis(Model(cut_off), EVIDENCE[:1]))[0].why)
    answer = planned(
        ("E01", words[:200]),
        new_names=[{"name": "limit", "purpose": words[:100]}],
        risks=[{"evidence": "E01", "text": words[:160]}],
        questions=[words[:140]],
    )
    model = Model(answer)
    result = await draft(model)
    texts = [result.steps[0].action, result.new_names[0].purpose, result.risks[0].text, result.questions[0]]
    assert all(text.endswith(" word…") for text in texts)
    limits = [int(limit) for limit in re.findall(r"'maxLength': (\d+)", str(model.schemas[0]))]
    assert limits == [200, 100, 100, 160, 140]


# -- all prompts of a run ---------------------------------------------------------------------------------------------


async def every_question() -> Model:
    """A run that takes every path: a planted fault, corrections, fewer steps and a bounce."""
    model = Model(
        *usual(),
        planned(("E01", "Call `apply_discount`."), risks=[{"evidence": "E02", "text": "`old_total` may differ."}]),
        CUT_OFF,
        *[planned(("E01 E03", "Round up."), questions=["Since when?"])] * 2,
    )
    labels = await analysis(model)
    first = plant_fault(await draft(model, PlanRequest(labels)))
    report = judge(Case(TICKET, [], EVIDENCE, labels), first, KnownNames(), [], revision=1, attempt=1).report
    second = await draft(model, PlanRequest(labels, previous=first, findings=report.findings))
    await draft(model, PlanRequest(labels, ["Mention the date."], second))
    return model


async def test_all_questions_of_a_run_begin_with_the_same_text() -> None:
    """The server keeps what it has read, so only what is new costs time."""
    model = await every_question()
    assert len(set(model.prompts)) == len(model.prompts) == 8
    introductions = {prompt.partition(TICKET)[0] for prompt in model.prompts}
    assert len(introductions) == 1
    plans = [material(prompt) for prompt in model.prompts[4:]]
    assert plans[0] == plans[1] == plans[2]
    assert plans[3].startswith(plans[0].partition("E02>>")[0]), "after a bounce, the other pieces are shown as well"


async def test_a_new_wording_gets_a_new_version() -> None:
    """The version is part of every brief. After a change of prompts or schemas, raise it and note the new hash."""
    model = await every_question()
    asked = [model.prompts, model.schemas, model.limits]
    assert (PROMPT_VERSION, sha256_of(asked)[:12]) == ("1", "507f523b8c8b")
