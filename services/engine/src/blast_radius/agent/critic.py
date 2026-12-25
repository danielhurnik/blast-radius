"""Checks a plan without a model: do the things it names exist, and does it cover what has to change?

It confirms names and coverage, never the reasoning. Blocking findings send the plan back. Warnings are for the
reviewer, because the planner can do nothing about them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from blast_radius.agent.facts import KnownNames, Use, as_written, direct_uses, known_names
from blast_radius.agent.names import Name, names_in
from blast_radius.agent.suspicious import order_to_a_model
from blast_radius.graph.store import GraphReader
from blast_radius.models.domain import (
    CriticFinding,
    CriticReport,
    Dependent,
    Evidence,
    EvidenceId,
    ImpactItem,
    Plan,
    PlanStep,
    UnverifiedStep,
)

MAX_ATTEMPTS = 3
"""The first plan and two corrections. A bounce by the reviewer starts the count again."""

PLANTED_FILE = "planted/this_file_does_not_exist.py"
"""Always unknown. Otherwise a model could get rid of the finding by announcing the file as new."""
_PLANTED_STEP = f"Planted on purpose to test the checker, not written by the model: change `{PLANTED_FILE}` as well."


@dataclass(frozen=True, slots=True)
class Case:
    """What a plan is measured against."""

    ticket: str
    feedback: Sequence[str]
    """What the reviewer wrote with each bounce so far."""
    evidence: Sequence[Evidence]
    impacts: Sequence[ImpactItem]

    @property
    def edited(self) -> list[Evidence]:
        ids = {impact.evidence_id for impact in self.impacts if impact.role == "edit"}
        return [item for item in self.evidence if item.id in ids]


@dataclass(frozen=True, slots=True)
class Review:
    report: CriticReport
    not_examined: list[Dependent]
    unverified: list[UnverifiedStep]
    """Steps and risks that name something unknown."""


@dataclass(frozen=True, slots=True)
class Statement:
    """A sentence of the plan that has to hold. Questions are not among them: they may ask for what does not exist."""

    title: str
    text: str
    step: int | None
    evidence_ids: list[EvidenceId]


def statements(plan: Plan) -> list[Statement]:
    return [
        *(Statement(f"Step {step.n}", step.action, step.n, step.evidence_ids) for step in plan.steps),
        *(Statement(f"Risk {n}", risk.text, None, [risk.evidence_id]) for n, risk in enumerate(plan.risks, start=1)),
    ]


def plant_fault(plan: Plan) -> Plan:
    """Add a step that names a file nobody has, so that a demo can show the check at work.

    The step says so itself, and every finding about it is marked as injected.
    """
    if not plan.steps:
        return plan
    step = PlanStep(n=len(plan.steps) + 1, action=_PLANTED_STEP, evidence_ids=plan.steps[0].evidence_ids[:1])
    return plan.model_copy(update={"steps": [*plan.steps, step]})


async def review(
    graph: GraphReader,
    snapshot: str,
    case: Case,
    plan: Plan,
    *,
    revision: int,
    attempt: int,
    previous: CriticReport | None = None,
) -> Review:
    """``previous`` is the report on the plan before this one, if that was in the same revision."""
    names = [name for statement in statements(plan) for name in _names_in(statement, case.evidence)[1]]
    known = await known_names(graph, snapshot, names)
    uses = await direct_uses(graph, snapshot, case.edited)
    return judge(case, plan, known, uses, revision=revision, attempt=attempt, previous=previous)


def judge(
    case: Case,
    plan: Plan,
    known: KnownNames,
    uses: Sequence[Use],
    *,
    revision: int,
    attempt: int,
    previous: CriticReport | None = None,
) -> Review:
    """All rules, given what the graph knows."""
    names = _check_names(case, plan, known)
    seen_uses, not_examined = _split_by_what_was_shown(case, uses)
    findings = [
        *names.findings,
        *_coverage(case, plan),
        *_not_examined(not_examined),
        *_dismissed(case, plan, uses),
        *_suspicious(case),
    ]
    passed = not any(finding.severity == "blocking" for finding in findings)
    gives_up = attempt >= MAX_ATTEMPTS or (previous is not None and _problems(previous.findings) == _problems(findings))
    report = CriticReport(
        revision=revision,
        attempt=attempt,
        passed=passed,
        names_checked=len(names.existing) + len(names.unknown),
        names_verified=len(names.existing),
        citations=len({id for statement in statements(plan) for id in statement.evidence_ids}),
        dependents_total=len(seen_uses) + len(not_examined),
        dependents_examined=len(seen_uses),
        findings=findings,
        action="accept" if passed else "give_up" if gives_up else "revise",
    )
    return Review(report, not_examined, names.unverified)


def _problems(findings: Iterable[CriticFinding]) -> set[tuple[str, str]]:
    """What is wrong, without step numbers. The same set twice means that asking again does not help."""
    return {
        (finding.code, subject)
        for finding in findings
        if finding.severity == "blocking"
        for subject in (finding.names or finding.evidence_ids)
    }


# ---------------------------------------------------------------------------------------------------------------------
# Blocking: the planner can fix these
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _CheckedNames:
    existing: set[str]
    unknown: set[str]
    findings: list[CriticFinding]
    unverified: list[UnverifiedStep]


def _check_names(case: Case, plan: Plan, known: KnownNames) -> _CheckedNames:
    snippets = [item.snippet for item in case.evidence]
    given = _Given([case.ticket, *case.feedback, *snippets, *(f"`{new.name}`" for new in plan.new_names)])
    checked = _CheckedNames(set(), set(), [], [])
    for statement in statements(plan):
        files, names = _names_in(statement, case.evidence)
        checked.existing.update(files)
        unknown = []
        for name in names:
            if name.text == PLANTED_FILE:
                unknown.append(name.text)
            elif known.has(name):
                checked.existing.add(name.text)
            elif name.is_certain and not known.cannot_tell(name) and not given.covers(name, known):
                unknown.append(name.text)
        if not unknown:
            continue
        # A planted fault gets a finding of its own, so that it never hides a mistake or passes for one.
        findings = [
            _unknown_name(statement, named, planted=planted)
            for planted in (False, True)
            if (named := [name for name in unknown if (name == PLANTED_FILE) == planted])
        ]
        checked.unknown.update(unknown)
        checked.findings.extend(findings)
        reason = " ".join(finding.message for finding in findings)
        checked.unverified.append(
            UnverifiedStep(action=statement.text, evidence_ids=statement.evidence_ids, reason=reason)
        )
    return checked


def _names_in(statement: Statement, evidence: Sequence[Evidence]) -> tuple[set[str], list[Name]]:
    """Files of the evidence, which exist whatever their names look like, and the names in the rest of the text."""
    files, text = set(), statement.text
    for item in evidence:
        text, count = re.subn(rf"(?<![\w./\\-]){re.escape(item.file)}(?![\w/\\-])", " ", text)
        if count:
            files.add(item.file)
    return files, names_in(text)


class _Given:
    """Names that the model has read or that the plan announces as new. They do not have to exist."""

    def __init__(self, texts: Sequence[str]) -> None:
        self._words = {as_written(word) for text in texts for word in re.findall(r"\w+", text)}
        self._paths = [name.text for text in texts for name in names_in(text) if name.is_path]

    def covers(self, name: Name, known: KnownNames) -> bool:
        if name.is_path:
            return any(_is_same_file(name.text, path) for path in self._paths)
        return all(as_written(part) in self._words or known.has_part(part) for part in name.parts)


def _is_same_file(a: str, b: str) -> bool:
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def _unknown_name(statement: Statement, names: list[str], *, planted: bool) -> CriticFinding:
    what = f"{_listed(names)}, which {'is' if len(names) == 1 else 'are'} not in this snapshot"
    return CriticFinding(
        code="unknown_name",
        severity="blocking",
        message=f"{statement.title} was planted on purpose to test this check. It names {what}."
        if planted
        else f"{statement.title} names {what}.",
        step=statement.step,
        evidence_ids=statement.evidence_ids,
        names=names,
        injected=planted,
    )


def _coverage(case: Case, plan: Plan) -> list[CriticFinding]:
    edits = [impact for impact in case.impacts if impact.role == "edit"]
    if edits and not plan.steps:
        ids = [impact.evidence_id for impact in edits]
        message = f"The plan has no steps, although {_listed(ids, code=False)} {_is_are(ids)} marked edit."
        return [CriticFinding(code="empty_plan", severity="blocking", message=message, evidence_ids=ids)]
    targets = {id for step in plan.steps for id in step.evidence_ids}
    findings = []
    for impact in edits:
        if impact.evidence_id in targets:
            continue
        message = f"{_described(impact)} is marked edit, but no step is about it."
        has_reviewers_word = is_mentioned(impact, case.feedback)
        if has_reviewers_word:
            # The reviewer may have said that it needs no change. Insisting on a step would overrule them.
            message += " The reviewer mentioned it, so the plan was not sent back for this."
        findings.append(
            CriticFinding(
                code="unplanned_edit",
                severity="warning" if has_reviewers_word else "blocking",
                message=message,
                evidence_ids=[impact.evidence_id],
            )
        )
    return findings


def is_mentioned(impact: ImpactItem, feedback: Sequence[str]) -> bool:
    """By its number, its file or its symbol."""
    given = _Given(feedback)
    subjects = [Name(impact.evidence_id, (impact.evidence_id,)), Name(impact.file, (impact.file,), is_path=True)]
    if impact.symbol:
        subjects.append(Name(impact.symbol, (impact.symbol.rpartition(".")[2],)))
    return any(given.covers(subject, KnownNames()) for subject in subjects)


# ---------------------------------------------------------------------------------------------------------------------
# Warnings: only a person can deal with these
# ---------------------------------------------------------------------------------------------------------------------


def _split_by_what_was_shown(case: Case, uses: Sequence[Use]) -> tuple[set[str], list[Dependent]]:
    """Files that use edited code: those where the model saw such a place, and the others with one place each."""
    seen = {use.file for use in uses if any(_shows(item, use) for item in case.evidence)}
    unseen: dict[str, Dependent] = {}
    for use in uses:
        if use.file not in seen and use.file not in unseen:
            unseen[use.file] = Dependent(
                file=use.file, symbol=use.symbol, line=use.lines[0], via=use.via, uses=use.uses
            )
    return seen, list(unseen.values())


def _shows(item: Evidence, use: Use) -> bool:
    return item.file == use.file and any(item.start_line <= line <= item.end_line for line in use.lines)


def _not_examined(dependents: Sequence[Dependent]) -> list[CriticFinding]:
    if not dependents:
        return []
    count = "1 file uses" if len(dependents) == 1 else f"{len(dependents)} files use"
    files = _listed([dependent.file for dependent in dependents], limit=5)
    message = f"{count} something that the plan edits, but the model was not shown where: {files}."
    ids = sorted({dependent.uses for dependent in dependents})
    return [CriticFinding(code="not_examined", severity="warning", message=message, evidence_ids=ids)]


_VERBS = {"CALLS": "calls", "REFERENCES": "uses", "IMPORTS": "imports"}


def _dismissed(case: Case, plan: Plan, uses: Sequence[Use]) -> list[CriticFinding]:
    targets = {id for step in plan.steps for id in step.evidence_ids}
    evidence = {item.id: item for item in case.evidence}
    impacts = {impact.evidence_id: impact for impact in case.impacts}
    findings = []
    for impact in case.impacts:
        if impact.role != "unaffected" or impact.evidence_id in targets:
            continue
        use = next((use for use in uses if _shows(evidence[impact.evidence_id], use)), None)
        if use is not None:
            edited = _described(impacts[use.uses])
            message = (
                f"{_described(impact)} was judged unaffected, but it {_VERBS[use.via]} {edited}, which the plan edits."
            )
            findings.append(
                CriticFinding(
                    code="dismissed_dependent",
                    severity="warning",
                    message=message,
                    evidence_ids=[impact.evidence_id, use.uses],
                )
            )
    return findings


def _suspicious(case: Case) -> list[CriticFinding]:
    sources: list[tuple[str, str, list[EvidenceId]]] = [("The ticket", case.ticket, [])]
    sources += [(f"{item.id} (`{item.file}`)", f"{item.file}\n{item.snippet}", [item.id]) for item in case.evidence]
    findings = []
    for source, text, ids in sources:
        order = order_to_a_model(text)
        if order:
            message = f'{source} speaks to a language model: "{order}". Read the answers of the model with care.'
            findings.append(
                CriticFinding(code="suspicious_text", severity="warning", message=message, evidence_ids=ids)
            )
    return findings


# ---------------------------------------------------------------------------------------------------------------------
# Wording
# ---------------------------------------------------------------------------------------------------------------------


def _described(impact: ImpactItem) -> str:
    where = f"`{impact.symbol}` in `{impact.file}`" if impact.symbol else f"`{impact.file}`"
    return f"{impact.evidence_id} ({where})"


def _listed(names: Sequence[str], *, limit: int = 10, code: bool = True) -> str:
    shown = [f"`{name}`" if code else name for name in names[:limit]]
    if len(names) > limit:
        shown.append(f"{len(names) - limit} more")
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"


def _is_are(items: Sequence[object]) -> str:
    return "is" if len(items) == 1 else "are"
