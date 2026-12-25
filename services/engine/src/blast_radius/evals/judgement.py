"""Measures what the language model adds to the search. The rules are in docs/evals.md, under "The model's judgement".

The model gets the pieces of code that the product would give it, judges them and writes a plan, with the same prompts
and the same check as in a run. A piece is right if the real commit edited its file.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import asdict, dataclass
from datetime import datetime
from itertools import combinations
from statistics import fmean, median
from typing import Any, Literal

from blast_radius.agent.answers import Reply, analyse, most_likely_first, write_plan
from blast_radius.agent.critic import Case as Material
from blast_radius.agent.critic import review
from blast_radius.agent.llm import ChatModel
from blast_radius.agent.prompts import PlanRequest
from blast_radius.errors import BlastError
from blast_radius.evals.datasets import Case, Dataset, same_snapshot
from blast_radius.evals.measure import compare
from blast_radius.models.api import all_channels
from blast_radius.models.domain import CriticReport, Evidence, ImpactItem, Model, Plan
from blast_radius.services import Services

log = logging.getLogger("blast_radius.evals")

_UNIT = 1000
"""Shares of right pairs are compared in steps of a tenth of a percentage point."""

PlanEnd = Literal["at once", "after a correction", "never", "no plan"]


class Judged(Model):
    """What one case has shown. Every list says for each piece whether it is right."""

    id: str
    search: list[bool]
    """In the order of the search."""
    product: list[bool]
    """In the order that the product makes of the search and the model."""
    marked: list[bool]
    """The pieces that the brief calls most likely to change."""
    dismissed: list[bool]
    """The pieces that it calls not affected."""
    plan: PlanEnd
    ms: float
    error: str | None = None
    """Why the model gave no answer that could be used."""


class Difference(Model):
    mean_difference: float
    ci_low: float
    ci_high: float
    p_value: float
    wins: int
    ties: int
    losses: int
    verdict: Literal["better", "worse", "no detectable difference"]


class JudgementReport(Model):
    id: str
    title: str
    ticket_source: str
    created_at: datetime
    code_commit: str
    code_dirty: bool
    config_hash: str
    model: str
    model_digest: str | None
    prompt_version: str
    scored_before: int
    cases: list[Judged]

    @property
    def comparable(self) -> list[Judged]:
        """The cases with something to put in order: at least one right piece and one that is not."""
        return [case for case in self.cases if any(case.search) and not all(case.search)]

    @property
    def pairs(self) -> tuple[float, float]:
        """The primary metric, for the search and for the product."""
        cases = self.comparable
        return fmean(right_pairs(case.search) for case in cases), fmean(right_pairs(case.product) for case in cases)

    @property
    def difference(self) -> Difference:
        cases = self.comparable
        found = compare(
            [right_pairs(case.search) for case in cases], [right_pairs(case.product) for case in cases], unit=_UNIT
        )
        return Difference(verdict=found.verdict, **asdict(found))

    @property
    def first_is_right(self) -> tuple[float, float]:
        cases = self.comparable
        return fmean(case.search[0] for case in cases), fmean(case.product[0] for case in cases)

    @property
    def marked_right(self) -> float:
        """Of the pieces called most likely to change, the share that the commit edited."""
        return _share([right for case in self.cases for right in case.marked])

    @property
    def dismissed_right(self) -> float:
        """Of the pieces called not affected, the share that the commit edited."""
        return _share([right for case in self.cases for right in case.dismissed])

    def plans(self, end: PlanEnd) -> int:
        return sum(case.plan == end for case in self.cases)

    @property
    def seconds(self) -> float:
        return median(case.ms for case in self.cases) / 1000


def right_pairs(order: Sequence[bool]) -> float:
    """Of all pairs of one right and one wrong piece, the share in which the right one stands higher."""
    pairs = [first for first, second in combinations(order, 2) if first != second]
    return fmean(pairs)


def _share(values: Sequence[bool]) -> float:
    return fmean(values) if values else 0.0


async def judge_all(
    services: Services, datasets: Sequence[Dataset], say: Callable[[str], None]
) -> dict[str, list[Judged]]:
    """Like ``run.measure``, but with the model. Takes about half a minute for every case."""
    retriever = await services.retriever()
    judged: dict[str, list[Judged]] = {dataset.name: [] for dataset in datasets}
    groups = same_snapshot(datasets)
    for number, ((repository, commit), questions) in enumerate(groups.items(), start=1):
        say(f"{number:>4} of {len(groups)}  {repository.stem} at {commit[:10]}")
        async with services.temporary_snapshot(repository, commit) as snapshot:
            for dataset, case in questions:
                found = await retriever.retrieve(snapshot.id, case.ticket, all_channels())
                judged[dataset.name].append(await _judge(services, snapshot.id, case, found.evidence))
    return judged


@dataclass(slots=True)
class _Asked:
    """The part of ``agent.calls`` that has nothing to do with a run."""

    chat: ChatModel

    async def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()) -> Reply:
        stream = self.chat.answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)
        text = "".join([piece async for piece in stream])
        return Reply(text, stream.stats.finish_reason, stream.stats.likelihood)


async def _judge(services: Services, snapshot: str, case: Case, evidence: Sequence[Evidence]) -> Judged:
    """An answer that cannot be used leaves the order of the search as it is."""
    edited = case.edited.keys()
    search = [item.file in edited for item in evidence]
    unusable = Judged(id=case.id, search=search, product=search, marked=[], dismissed=[], plan="no plan", ms=0)
    asked = _Asked(services.chat)
    started = time.perf_counter()
    try:
        analysis = await analyse(asked.ask, case.ticket, evidence, num_ctx=services.settings.num_ctx)
    except BlastError as error:
        log.warning("%s: %s", case.id, error.message)
        return unusable.model_copy(update={"error": error.message, "ms": _ms_since(started)})
    order = most_likely_first(analysis.evidence, analysis.judgements)
    order += [item for item in evidence if item not in order]
    judged = unusable.model_copy(
        update={
            "product": [item.file in edited for item in order],
            "marked": _with_role("edit", analysis.impacts, edited),
            "dismissed": _with_role("unaffected", analysis.impacts, edited),
        }
    )
    try:
        plan = await _plan(services, snapshot, case.ticket, analysis.evidence, analysis.impacts, asked)
    except BlastError as error:
        log.warning("%s: %s", case.id, error.message)
        return judged.model_copy(update={"error": error.message, "ms": _ms_since(started)})
    return judged.model_copy(update={"plan": plan, "ms": _ms_since(started)})


def _with_role(role: str, impacts: Sequence[ImpactItem], edited: AbstractSet[str]) -> list[bool]:
    return [impact.file in edited for impact in impacts if impact.role == role]


async def _plan(
    services: Services,
    snapshot: str,
    ticket: str,
    evidence: Sequence[Evidence],
    impacts: Sequence[ImpactItem],
    asked: _Asked,
) -> PlanEnd:
    """Plan and check, as the agent does until the first brief."""
    material = Material(ticket, [], evidence, impacts)
    plan: Plan | None = None
    report: CriticReport | None = None
    attempt = 0
    while report is None or report.action == "revise":
        attempt += 1
        request = PlanRequest(impacts=impacts, previous=plan, findings=report.findings if report else ())
        plan = (await write_plan(asked.ask, ticket, evidence, request)).plan
        checked = await review(services.graph, snapshot, material, plan, revision=1, attempt=attempt, previous=report)
        report = checked.report
    if not report.passed:
        return "never"
    return "at once" if attempt == 1 else "after a correction"


def _ms_since(started: float) -> float:
    return (time.perf_counter() - started) * 1000
