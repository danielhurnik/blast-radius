"""Asks the model for its judgements and for the plan, and reads what comes back.

An answer is decoded against a JSON schema, so its shape is right by construction. Two things can still go wrong, and
asking the same question again would change neither, because the same prompt gives the same text: the answer can be cut
off, and a string can stop in the middle of a word when it reaches its limit.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import Field, TypeAdapter, ValidationError

from blast_radius.agent.prompts import (
    JUDGEMENT_TOKENS,
    PLAN_TOKENS,
    PlanRequest,
    case,
    fitting,
    judgement_task,
    plan_task,
    shown_as,
)
from blast_radius.errors import ModelOutputInvalid
from blast_radius.models.domain import Evidence, EvidenceId, ImpactItem, Model, NewName, Plan, PlanStep, Risk, Role
from blast_radius.ollama import ContextOverflow

MAX_EDITS = 3
"""How many pieces are marked as an edit. The model would change most of what it sees, and the fourth guess is rarely
right."""
_CHOICES = ("yes", "no")

MAX_STEPS = 6
_FEWER_STEPS = 3
_WHY, _ACTION, _NAME, _PURPOSE, _RISK, _QUESTION = 140, 200, 100, 100, 160, 140
"""Characters. The prompt asks for fewer words than fit, so these are rarely reached. A name can be a whole path, and
one that is cut off would no longer cover the steps that use it."""


@dataclass(frozen=True, slots=True)
class Reply:
    text: str
    finish_reason: str
    """``length`` when the answer was cut off."""
    likelihood: Mapping[str, float] = field(default_factory=dict)
    """Of each of the ``choices``, as in ``ChatStats``. Empty when nobody measured it."""


class Ask(Protocol):
    async def __call__(
        self, prompt: str, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> Reply:
        """May raise ``ContextOverflow``. ``choices`` are words whose likelihood is wanted."""
        ...


@dataclass(frozen=True, slots=True)
class Judgement:
    """What the model says about one piece, without having seen the others."""

    why: str
    change: bool
    certainty: float
    """How much likelier a yes was than a no, as a logarithm. The model says yes too often, so this is what tells two
    pieces apart."""


@dataclass(frozen=True, slots=True)
class Analysis:
    impacts: list[ImpactItem]
    evidence: list[Evidence]
    """What the model was shown. The rest did not fit."""
    judgements: dict[EvidenceId, Judgement]


@dataclass(frozen=True, slots=True)
class Draft:
    plan: Plan
    evidence: list[Evidence]
    """The evidence without what did not fit into the prompt."""


# ---------------------------------------------------------------------------------------------------------------------
# Asking
# ---------------------------------------------------------------------------------------------------------------------


async def analyse(ask: Ask, ticket: str, evidence: Sequence[Evidence], *, num_ctx: int) -> Analysis:
    """One question for every piece, and then roles for all of them."""
    shown = fitting(ticket, evidence, num_ctx)
    judgements = {item.id: await judgement_of(item, ask, ticket, shown) for item in shown}
    return Analysis(_impacts(shown, judgements), shown, judgements)


async def judgement_of(item: Evidence, ask: Ask, ticket: str, evidence: Sequence[Evidence]) -> Judgement:
    """Does this piece have to change? Of the other evidence, the model is not even told that it exists."""
    prompt = f"{case(ticket, evidence, [item])}\n\n{judgement_task(item.id)}"
    try:
        reply = await ask(prompt, _judgement_schema(item.id), JUDGEMENT_TOKENS, _CHOICES)
    except ContextOverflow as error:
        raise ContextOverflow(_TOO_LONG) from error
    if reply.finish_reason == "length":
        raise ModelOutputInvalid(f"The model did not finish its judgement of {item.id}. {_ADVICE}")
    return _read_judgement(reply, item.id)


async def write_plan(ask: Ask, ticket: str, evidence: Sequence[Evidence], request: PlanRequest) -> Draft:
    """``evidence`` is what was judged. Of it, the model sees the pieces that a step may be about. Without any, it is
    not asked at all."""
    if not request.targets:
        return Draft(Plan(steps=[], new_names=[], risks=[], questions=[]), list(evidence))
    affected = [item for item in evidence if item.id in request.targets]

    async def attempt(shown: list[Evidence]) -> Draft:
        left_out = affected[len(shown) :]
        for max_steps in (MAX_STEPS, _FEWER_STEPS):
            prompt = f"{case(ticket, evidence, shown)}\n\n{plan_task(request, max_steps=max_steps)}"
            reply = await ask(prompt, _plan_schema(request, max_steps), PLAN_TOKENS)
            if reply.finish_reason != "length":
                kept = [item for item in evidence if item not in left_out]
                return Draft(_read_plan(reply.text, request.targets), kept)
        raise ModelOutputInvalid(f"The model did not finish its plan, not even one of {_FEWER_STEPS} steps. {_ADVICE}")

    return await _with_what_fits(attempt, affected)


async def _with_what_fits[T](attempt: Callable[[list[Evidence]], Awaitable[T]], evidence: list[Evidence]) -> T:
    """Leave out the lowest-ranked piece until the prompt fits."""
    while True:
        try:
            return await attempt(evidence)
        except ContextOverflow as error:
            if len(evidence) == 1:
                raise ContextOverflow(_TOO_LONG) from error
            evidence = evidence[:-1]


_ADVICE = "A shorter ticket may help, or a larger model (BLAST_CHAT_MODEL)."
_TOO_LONG = (
    "The ticket and a single piece of code are too long for the model. Shorten the ticket, or raise BLAST_NUM_CTX."
)

# ---------------------------------------------------------------------------------------------------------------------
# The shape of an answer
# ---------------------------------------------------------------------------------------------------------------------


class _Judgement(Model):
    why: str
    change: Literal["yes", "no"]


class _Step(Model):
    targets: list[EvidenceId] = Field(min_length=1)
    action: str


class _Risk(Model):
    evidence: EvidenceId
    text: str


class _PlanAnswer(Model):
    steps: list[_Step]
    new_names: list[NewName]
    risks: list[_Risk]
    questions: list[str]


_JUDGEMENT_ANSWER: TypeAdapter[dict[EvidenceId, _Judgement]] = TypeAdapter(dict[EvidenceId, _Judgement])


def _judgement_schema(id: EvidenceId) -> dict[str, Any]:
    """The reason comes first, so that the verdict follows from it. The number is in the answer because the page reads
    it while it is being written."""
    return _object({id: _object({"why": _text(_WHY), "change": {"type": "string", "enum": list(_CHOICES)}})})


def _plan_schema(request: PlanRequest, max_steps: int) -> dict[str, Any]:
    targets = {"type": "string", "enum": request.targets}
    step = _object({"targets": _list(targets, 3, min_items=1) | {"uniqueItems": True}, "action": _text(_ACTION)})
    return _object(
        {
            "steps": _list(step, max_steps, min_items=1),
            "new_names": _list(_object({"name": _text(_NAME), "purpose": _text(_PURPOSE)}), 3),
            "risks": _list(_object({"evidence": targets, "text": _text(_RISK)}), 3),
            "questions": _list(_text(_QUESTION), 3),
        }
    )


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _list(items: dict[str, Any], max_items: int, *, min_items: int = 0) -> dict[str, Any]:
    return {"type": "array", "items": items, "minItems": min_items, "maxItems": max_items}


def _text(limit: int) -> dict[str, Any]:
    return {"type": "string", "maxLength": limit}


# ---------------------------------------------------------------------------------------------------------------------
# Reading a judgement
# ---------------------------------------------------------------------------------------------------------------------


def _read_judgement(reply: Reply, id: EvidenceId) -> Judgement:
    try:
        answer = _JUDGEMENT_ANSWER.validate_json(reply.text)
    except ValidationError as error:
        raise _unreadable(f"judgement of {id}", error) from error
    if answer.keys() != {id}:
        raise ModelOutputInvalid(f"The model was asked about {id}, but its answer is about something else. {_ADVICE}")
    why, change = answer[id].why, answer[id].change == "yes"
    odds = reply.likelihood or {"yes": change, "no": not change}
    return Judgement(tidy(why, _WHY), change, odds["yes"] - odds["no"])


# ---------------------------------------------------------------------------------------------------------------------
# From judgements to roles
# ---------------------------------------------------------------------------------------------------------------------


def most_likely_first(evidence: Sequence[Evidence], judgements: Mapping[EvidenceId, Judgement]) -> list[Evidence]:
    """What the model would change comes before the rest. Within both, the place that the search gave a piece and its
    place by the model's certainty count the same, because each of them alone is wrong more often: see
    docs/adr/006-one-piece-at-a-time.md."""
    surest = sorted(evidence, key=lambda item: -judgements[item.id].certainty)
    places = {item.id: by_search + surest.index(item) for by_search, item in enumerate(evidence)}
    return sorted(evidence, key=lambda item: (not judgements[item.id].change, places[item.id]))


def _impacts(evidence: Sequence[Evidence], judgements: Mapping[EvidenceId, Judgement]) -> list[ImpactItem]:
    edits = [item for item in most_likely_first(evidence, judgements)[:MAX_EDITS] if judgements[item.id].change]
    impacts = []
    for item in evidence:
        role, note = _role(item, judgements[item.id], edits)
        impacts.append(
            ImpactItem(
                evidence_id=item.id,
                file=item.file,
                symbol=item.symbol,
                start_line=item.start_line,
                end_line=item.end_line,
                relation=item.relation,
                hops=item.hops,
                role=role,
                why=judgements[item.id].why,
                note=note,
            )
        )
    return impacts


def _role(item: Evidence, judgement: Judgement, edits: Sequence[Evidence]) -> tuple[Role, str]:
    """The note is what the reader has to know about a role that does not simply repeat the model."""
    used = shown_as(item.path[-2], [edit for edit in edits if edit != item]) if item.relation == "dependent" else None
    uses = f"uses `{used.symbol or used.file}` ({used.id}), which may change" if used else ""
    if item in edits:
        only_found_through_it = uses and item.found_by == ["graph"]
        return (
            "edit",
            f"It was found because it {uses}. It may not need an edit itself." if only_found_through_it else "",
        )
    if uses:
        return "check", f"It {uses}."
    if judgement.change:
        return "check", "The model would change this too, but other pieces are more likely."
    return "unaffected", ""


# ---------------------------------------------------------------------------------------------------------------------
# Reading a plan
# ---------------------------------------------------------------------------------------------------------------------


def _read_plan(text: str, targets: Sequence[EvidenceId]) -> Plan:
    try:
        answer = _PlanAnswer.model_validate_json(text)
    except ValidationError as error:
        raise _unreadable("plan", error) from error
    named = {id for step in answer.steps for id in step.targets} | {risk.evidence for risk in answer.risks}
    if not named <= set(targets):
        wrong = ", ".join(sorted(named - set(targets)))
        raise ModelOutputInvalid(f"The model's plan is about evidence that it was not given ({wrong}). {_ADVICE}")

    # An empty string is how the model leaves something out.
    steps = [(words, dict.fromkeys(step.targets)) for step in answer.steps if (words := tidy(step.action, _ACTION))]
    names = {
        name: tidy(new.purpose, _PURPOSE) for new in answer.new_names if (name := tidy(new.name, _NAME).strip("`"))
    }
    risks = [(words, risk.evidence) for risk in answer.risks if (words := tidy(risk.text, _RISK))]
    questions = dict.fromkeys(words for question in answer.questions if (words := tidy(question, _QUESTION)))
    return Plan(
        steps=[PlanStep(n=n, action=words, evidence_ids=list(ids)) for n, (words, ids) in enumerate(steps, start=1)],
        new_names=[NewName(name=name, purpose=purpose) for name, purpose in names.items()],
        risks=[Risk(text=words, evidence_id=id) for words, id in risks],
        questions=list(questions),
    )


def _unreadable(what: str, error: ValidationError) -> ModelOutputInvalid:
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"])
    reason = f"{where}: {first['msg']}" if where else first["msg"]
    return ModelOutputInvalid(f"The model's {what} could not be read ({reason}). {_ADVICE}")


def tidy(text: str, limit: int) -> str:
    """One line. Text that ran into its limit goes back to the last whole word and gets an ellipsis."""
    was_cut = len(text) >= limit and not text.endswith((".", "!", "?"))
    if was_cut:
        text = re.sub(r"\S+\Z", "", text) or text
    text = " ".join(text.split())
    if text.count("`") % 2:
        # Of code that was cut off, nothing is left to read. Anywhere else, the mark itself is the mistake.
        start = text.rindex("`")
        text = text[:start] if was_cut else text[:start] + text[start + 1 :]
    if not re.search(r"\w", text):
        return ""
    return f"{text.rstrip(' ,;:-(')}…" if was_cut else text.strip()
