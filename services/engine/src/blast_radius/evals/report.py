"""Turns the outcomes of all cases into one report: tables, comparisons, and the sentences that belong next to them.

Pure functions. The sentences are made from the numbers, so that a result can never be described better than it is.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from math import floor, log10
from statistics import fmean
from typing import Literal

from blast_radius.evals.datasets import Case, Dataset
from blast_radius.evals.measure import Scores, at_random, compare, score
from blast_radius.models.domain import (
    Channel,
    EvalCase,
    EvalContrast,
    EvalCut,
    EvalDataset,
    EvalDiagnostics,
    EvalReach,
    EvalReport,
    EvalRow,
    Ranker,
)

RANKERS: dict[Ranker, tuple[tuple[Channel, ...], bool]] = {
    "vector": (("vector",), False),
    "vector+graph": (("vector",), True),
    "lexical": (("lexical",), False),
    "lexical+graph": (("lexical",), True),
    "hybrid": (("lexical", "vector"), False),
    "hybrid+graph": (("lexical", "vector"), True),
}
"""Text channels, and whether the graph re-scores their result."""

CONTRASTS: tuple[tuple[Ranker, Ranker], ...] = (
    ("hybrid", "hybrid+graph"),
    ("vector", "vector+graph"),
    ("lexical", "lexical+graph"),
)
"""The first one is the question that the evals were made for."""

_CHURN: Ranker = "churn"

Way = Literal["dependents", "dependencies", "either", "similar", "same_folder"]
WAYS: tuple[Way, ...] = ("dependents", "dependencies", "either", "similar", "same_folder")


@dataclass(frozen=True, slots=True)
class Outcome:
    """What one case has shown."""

    case: Case
    files: int
    """How many files are indexed."""
    code: frozenset[str]
    expected: frozenset[str]
    """Edited files that are indexed, so that a ranker could find them."""
    localized: bool
    orders: dict[Ranker, list[str]]
    start: str
    """The expected file with the largest diff."""
    reach: dict[str, frozenset[str]]
    """What can be found from ``start``, by way of looking around. Empty when it is the only expected file."""
    sites_resolved: int
    sites_total: int


@dataclass(frozen=True, slots=True)
class Provenance:
    created_at: datetime
    code_commit: str
    code_dirty: bool
    config_hash: str
    seed_files: int
    embedding_model: str
    embedding_digest: str
    scored_before: int
    parameters_changed: bool


def make_report(dataset: Dataset, outcomes: Sequence[Outcome], origin: Provenance) -> EvalReport:
    described = _describe(dataset, outcomes)
    cuts = _cuts(outcomes)
    diagnostics = _diagnose(outcomes, origin.seed_files)
    return EvalReport(
        id=dataset.name if dataset.split != "dev" else f"{dataset.name}-dev",
        created_at=origin.created_at,
        dataset=described,
        code_commit=origin.code_commit,
        code_dirty=origin.code_dirty,
        config_hash=origin.config_hash,
        embedding_model=origin.embedding_model,
        embedding_digest=origin.embedding_digest,
        scored_before=origin.scored_before,
        parameters_changed=origin.parameters_changed,
        cuts=cuts,
        diagnostics=diagnostics,
        cases=[_case(outcome) for outcome in outcomes],
        statement=_statement(described, cuts, diagnostics, origin),
    )


def _describe(dataset: Dataset, outcomes: Sequence[Outcome]) -> EvalDataset:
    excluded = dict(dataset.excluded)
    if lost := len(dataset.cases) - len(outcomes):
        excluded["only files that are not indexed"] = lost
    return EvalDataset(
        name=dataset.name,
        title=dataset.title,
        origin=dataset.origin,
        ticket_source=dataset.ticket_source,
        split=dataset.split,
        cases=len(outcomes),
        corpus_files_mean=fmean(outcome.files for outcome in outcomes),
        expected_files_mean=fmean(len(outcome.expected) for outcome in outcomes),
        not_indexed=sum(len(outcome.case.edited) - len(outcome.expected) for outcome in outcomes),
        localized_cases=sum(outcome.localized for outcome in outcomes),
        sites_resolved_share=sum(outcome.sites_resolved for outcome in outcomes)
        / max(1, sum(outcome.sites_total for outcome in outcomes)),
        excluded=excluded,
        sha256=dataset.sha256,
    )


# ---------------------------------------------------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Question:
    """What is scored: lists of files against the files that should be in them."""

    files: int
    expected: frozenset[str]
    orders: dict[Ranker, list[str]]


def _cuts(outcomes: Sequence[Outcome]) -> list[EvalCut]:
    everything = [_Question(outcome.files, outcome.expected, outcome.orders) for outcome in outcomes]
    not_localized = [question for question, outcome in zip(everything, outcomes, strict=True) if not outcome.localized]
    code_only = [_only_code(outcome) for outcome in outcomes if outcome.expected & outcome.code]
    cuts = [_cut("all", everything)]
    if 0 < len(not_localized) < len(everything):
        cuts.append(_cut("not_localized", not_localized))
    if code_only:
        cuts.append(_cut("code_only", code_only))
    return cuts


def _only_code(outcome: Outcome) -> _Question:
    """Other files leave the lists before the first ten are taken, so nobody loses a place to a document."""
    orders = {ranker: [file for file in order if file in outcome.code] for ranker, order in outcome.orders.items()}
    return _Question(len(outcome.code), outcome.expected & outcome.code, orders)


def _cut(name: Literal["all", "not_localized", "code_only"], questions: Sequence[_Question]) -> EvalCut:
    scores: dict[Ranker, list[Scores]] = {
        ranker: [score(question.orders[ranker], question.expected) for question in questions]
        for ranker in (*RANKERS, _CHURN)
    }
    scores["random"] = [at_random(question.files, len(question.expected)) for question in questions]
    contrasts = []
    for baseline, treatment in CONTRASTS:
        compared = compare(
            [found.recall_at_10 for found in scores[baseline]], [found.recall_at_10 for found in scores[treatment]]
        )
        contrasts.append(
            EvalContrast(
                baseline=baseline,
                treatment=treatment,
                primary=(baseline, treatment) == CONTRASTS[0],
                verdict=compared.verdict,
                **asdict(compared),
            )
        )
    rows = [EvalRow(ranker=ranker, **asdict(Scores.mean(found))) for ranker, found in scores.items()]
    return EvalCut(name=name, cases=len(questions), rows=rows, contrasts=contrasts)


def _case(outcome: Outcome) -> EvalCase:
    case = outcome.case
    return EvalCase(
        id=case.id,
        title=case.title,
        commit=case.commit,
        parent=case.parent,
        kind_of_change=case.kind_of_change,
        localized=outcome.localized,
        expected=sorted(outcome.expected),
        top={ranker: outcome.orders[ranker][:10] for ranker in RANKERS},
        recall_at_10={ranker: score(outcome.orders[ranker], outcome.expected).recall_at_10 for ranker in RANKERS},
    )


def _diagnose(outcomes: Sequence[Outcome], seed_files: int) -> EvalDiagnostics:
    from_text = [ranker for ranker, (_, with_graph) in RANKERS.items() if not with_graph]
    several = [outcome for outcome in outcomes if outcome.reach]
    return EvalDiagnostics(
        entry_points={
            ranker: fmean(not outcome.expected.isdisjoint(outcome.orders[ranker][:seed_files]) for outcome in outcomes)
            for ranker in from_text
        },
        reach_cases=len(several),
        reach=[
            EvalReach(
                way=way,
                found=fmean(
                    len(outcome.reach[way] & outcome.expected) / (len(outcome.expected) - 1) for outcome in several
                ),
                files=fmean(len(outcome.reach[way]) for outcome in several),
            )
            for way in WAYS
        ]
        if several
        else [],
    )


# ---------------------------------------------------------------------------------------------------------------------
# Sentences
# ---------------------------------------------------------------------------------------------------------------------


def _statement(
    dataset: EvalDataset, cuts: Sequence[EvalCut], diagnostics: EvalDiagnostics, origin: Provenance
) -> list[str]:
    everything, *rest = cuts
    sentences = _on_the_graph(everything)
    without_names = next((cut for cut in rest if cut.name == "not_localized"), None)
    if without_names:
        before, after = _primary_recall(without_names)
        sentences.append(
            f"An edited file or something defined in one is named in {dataset.localized_cases} of {dataset.cases} "
            f"tickets. For the rest, recall at 10 goes from {before} to {after} with the graph: "
            f"{without_names.contrasts[0].verdict}."
        )
    elif dataset.localized_cases == dataset.cases:
        sentences.append(
            "Every ticket names an edited file or something defined in one, so these cases say nothing about tickets "
            "that do not."
        )
    if diagnostics.reach:
        by_way = {reach.way: reach for reach in diagnostics.reach}
        graph, similar = by_way["either"], by_way["similar"]
        sentences.append(
            f"In {counted(diagnostics.reach_cases, 'case')} more than one file was edited. From the one with the most "
            f"changes, the graph leads to {graph.found:.0%} of the others, among {counted(round(graph.files), 'file')} "
            f"on average. As many files with the most similar code contain {similar.found:.0%} of them."
        )
    sentences.append(_on_repetition(dataset, origin))
    return sentences


def _on_the_graph(cut: EvalCut) -> list[str]:
    """The first sentence is also shown without the others, so it has to be the whole truth."""
    contrast = cut.contrasts[0]
    before, after = _primary_recall(cut)
    if cut.cases == 1:
        return [
            f"There is only one case, and it says nothing about others: its recall at 10 is {before} after the text "
            f"search and {after} after following the code graph."
        ]
    if contrast.wins == contrast.losses == 0:
        return [
            f"Following the code graph after the text search changed recall at 10 in none of the {cut.cases} cases."
        ]
    moved = f"recall at 10 from {before} to {after}"
    interval = f"{signed(contrast.ci_low)} to {signed(contrast.ci_high)}"
    if contrast.verdict == "no detectable difference":
        reason = (
            f"The 95% interval of the difference, {interval}, contains zero"
            if contrast.ci_low <= 0 <= contrast.ci_high
            else "If a coin decided for every case whether the graph helps or hurts, a difference this large would "
            f"come up {contrast.p_value:.1%} of the time"
        )
        return [
            f"Following the code graph after the text search moved {moved}. {reason}, so these cases do not show that "
            "the graph helps, or that it hurts.",
            f"With {cut.cases} cases, a difference below about {(contrast.ci_high - contrast.ci_low) / 2:.2g} "
            "would probably go unnoticed.",
        ]
    verb = "raised" if contrast.verdict == "better" else "lowered"
    return [
        f"Following the code graph after the text search {verb} {moved} (95% interval of the difference {interval})."
    ]


def _on_repetition(dataset: EvalDataset, origin: Provenance) -> str:
    if dataset.split == "dev":
        return "Development may look at these cases, so the numbers say nothing about other tickets."
    if origin.scored_before == 0:
        return "This is the first time that these cases have been scored."
    times = "once" if origin.scored_before == 1 else f"{origin.scored_before} times"
    if origin.parameters_changed:
        return (
            f"These cases had been scored {times} before, and the parameters were changed in between, "
            "so they are no longer unseen."
        )
    return f"These cases had been scored {times} before, always with the same parameters."


def _primary_recall(cut: EvalCut) -> tuple[str, str]:
    recall = {row.ranker: f"{row.recall_at_10:.3f}" for row in cut.rows}
    return recall["hybrid"], recall["hybrid+graph"]


def signed(value: float) -> str:
    """With a real minus sign, and enough digits that a number which only just misses zero does not seem to reach it."""
    if value == 0:
        return "0"
    digits = max(3, -floor(log10(abs(value))))
    return f"{'+' if value > 0 else '\u2212'}{abs(value):.{digits}f}"


def counted(number: int, thing: str) -> str:
    return f"{number} {thing}{'' if number == 1 else 's'}"
