"""Puts the brief together, and writes it as a document.

The document is Markdown that people paste into other tools. What a model, a ticket or a repository has written appears
in it as plain text or as code. It must never become a link, a picture, a heading or HTML there.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from blast_radius.agent.critic import Review
from blast_radius.agent.facts import MAX_TESTS
from blast_radius.canonical import sha256_of, sha256_text
from blast_radius.models.domain import (
    Brief,
    Dependent,
    EvidenceId,
    ImpactItem,
    Plan,
    Provenance,
    Role,
    TestLink,
)


def compose(
    *,
    run_id: str,
    title: str,
    ticket: str,
    impacts: Sequence[ImpactItem],
    plan: Plan,
    review: Review,
    tests: Sequence[TestLink],
    provenance: Provenance,
) -> Brief:
    """What the reviewer signs. Steps and risks that failed the check are taken out of the plan and listed apart."""
    failed = {item.action for item in review.unverified}
    steps = [step for step in plan.steps if step.action not in failed]
    risks = [risk for risk in plan.risks if risk.text not in failed]
    brief = Brief(
        run_id=run_id,
        revision=review.report.revision,
        ticket_title=title,
        ticket_sha256=sha256_text(ticket),
        impacts=list(impacts),
        plan=plan.model_copy(update={"steps": steps, "risks": risks}),
        unverified=review.unverified,
        tests=list(tests),
        not_examined=review.not_examined,
        critic=review.report,
        check_status="passed" if review.report.passed else "unresolved",
        provenance=provenance,
        sha256="0" * 64,
    )
    return brief.model_copy(update={"sha256": sha256_of(brief, exclude={"sha256"})})


# ---------------------------------------------------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------------------------------------------------

_SCRIPTED = "**No model was used.** A fixed script wrote every answer in this brief."
_APPROVAL = "Approvals are recorded in the audit log, not here."
_NOTHING = (
    "**Nothing in the evidence seems to be affected.** Either the ticket is about something that does not exist yet, "
    "or the search missed the right place."
)
_NO_TESTS = "None. The code graph shows no test that imports it or calls it within three steps."
_MORE_TESTS = f"There may be more. Only the {MAX_TESTS} closest are listed."


def to_markdown(brief: Brief) -> str:
    plan = brief.plan
    has_edits = any(impact.role == "edit" for impact in brief.impacts)
    is_affected = has_edits or any(impact.role == "check" for impact in brief.impacts)
    blocks = [
        _SCRIPTED if brief.provenance.provider == "scripted" else "",
        f"# {_plain(brief.ticket_title)}",
        f"Impact brief, revision {brief.revision}. {_APPROVAL}",
        _objections(brief),
        _what_was_checked(brief),
        "" if is_affected or plan.steps else _NOTHING,
        _section("Most likely to change", _impacts(brief, "edit")),
        _section("Also worth checking", _impacts(brief, "check")),
        _section(
            "Plan", [f"**Step {step.n}** {_ids(step.evidence_ids)}: {_plain(step.action)}" for step in plan.steps]
        ),
        _section(
            "Could not be verified, so not part of the plan",
            [f"{_plain(item.action)} {_ids(item.evidence_ids)} {_plain(item.reason)}" for item in brief.unverified],
        ),
        _section("New names", [f"{_code(new.name)}. {_plain(new.purpose)}".rstrip() for new in plan.new_names]),
        _section("Risks", [f"{_plain(risk.text)} {_ids([risk.evidence_id])}" for risk in plan.risks]),
        _section("Open questions", [_plain(question) for question in plan.questions]),
        _section("Tests that reach this code", _tests(brief) if has_edits else []),
        _section(
            "Uses the edited code, but the model has not seen it",
            [_dependent(dependent) for dependent in brief.not_examined],
        ),
        _section("Remarks of the checker", _remarks(brief)),
        _section("Not affected", _impacts(brief, "unaffected")),
        _section("Origin", _origin(brief)),
    ]
    return "\n\n".join(filter(None, blocks)) + "\n"


def _section(title: str, items: Sequence[str]) -> str:
    return "\n".join([f"## {title}", "", *(f"- {item}" for item in items)]) if items else ""


def _objections(brief: Brief) -> str:
    """Why the checker has given up."""
    if brief.check_status == "passed":
        return ""
    sentences = [
        "**Not fully checked.**",
        f"The plan still had problems after {count(brief.critic.attempt - 1, 'correction')}.",
    ]
    if brief.unverified:
        sentences.append(f"{count(len(brief.unverified), 'statement')} could not be verified, see below.")
    sentences += [
        _plain(finding.message)
        for finding in brief.critic.findings
        if finding.severity == "blocking" and finding.code != "unknown_name"
    ]
    return " ".join(sentences)


def _what_was_checked(brief: Brief) -> str:
    critic = brief.critic
    text = (
        "The checker confirms that the files and symbols named in the steps and risks exist. It found "
        f"{critic.names_verified} of {critic.names_checked}. It does not check the reasoning or the open questions."
    )
    if critic.dependents_total:
        text += (
            " Of the files that directly use the edited code, the model has seen "
            f"{critic.dependents_examined} of {critic.dependents_total}."
        )
    return text


def _impacts(brief: Brief, role: Role) -> list[str]:
    return [
        " ".join(filter(None, [f"**{impact.evidence_id}** {_place(impact)}.", _plain(impact.why), _plain(impact.note)]))
        for impact in brief.impacts
        if impact.role == role
    ]


def _place(impact: ImpactItem) -> str:
    symbol = f"{_code(impact.symbol)} in " if impact.symbol else ""
    return f"{symbol}{_code(impact.file)}, lines {impact.start_line} to {impact.end_line}"


def _tests(brief: Brief) -> list[str]:
    if not brief.tests:
        return [_NO_TESTS]
    lines = [
        f"{', '.join(map(_code, [test.file, *test.symbols]))}: {count(test.hops, 'step')} away" for test in brief.tests
    ]
    return [*lines, _MORE_TESTS] if len(lines) == MAX_TESTS else lines


def _dependent(dependent: Dependent) -> str:
    symbol = f" in {_code(dependent.symbol)}" if dependent.symbol else ""
    return f"{_code(dependent.file)}, line {dependent.line}{symbol}: uses {dependent.uses}"


def _remarks(brief: Brief) -> list[str]:
    """Warnings, except for the one that has a section of its own."""
    return [
        _plain(finding.message)
        for finding in brief.critic.findings
        if finding.severity == "warning" and finding.code != "not_examined"
    ]


def _origin(brief: Brief) -> list[str]:
    origin = brief.provenance
    lines = [f"Repository: {_code(origin.snapshot)}, commit {_code(origin.commit)}"]
    if origin.provider == "scripted":
        lines.append(f"Model: none, the answers come from {_code(origin.model)}")
    else:
        speed = f", {origin.tokens_per_second:.0f} tokens per second" if origin.tokens_per_second else ""
        lines += [
            f"Model: {_code(origin.model)}{_digest(origin.model_digest)}, seed {origin.seed}, "
            f"prompts of version {origin.prompt_version}",
            f"Work: {origin.input_tokens:,} tokens read and {origin.output_tokens:,} written in "
            f"{origin.ms / 1000:.1f} seconds{speed}",
        ]
    return [
        *lines,
        f"Search: {_code(origin.embedding_model)}{_digest(origin.embedding_digest)}, "
        f"parameters {_code(origin.retrieval_config)}",
        f"Ticket: SHA-256 {_code(brief.ticket_sha256)}",
        f"Brief: SHA-256 {_code(brief.sha256)}, run {_code(brief.run_id)}",
    ]


def _digest(digest: str | None) -> str:
    return f", digest {_code(digest)}" if digest else ""


def _ids(ids: Sequence[EvidenceId]) -> str:
    return f"({', '.join(ids)})"


def count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


# ---------------------------------------------------------------------------------------------------------------------
# Text from outside
# ---------------------------------------------------------------------------------------------------------------------

_PIECES = re.compile(
    r"(?P<code>`[^`]+`)"
    # These become links or notify somebody, on some sites even without any markup.
    r"|(?P<address>[^\s`]*(?:://|\bwww\.|@)[^\s`]*)"
    r"|(?P<markup>[\\`*_\[\]<>|~&])"
)


def _plain(text: str) -> str:
    """One line in which nothing has a meaning except for code in backticks."""

    def shown(piece: re.Match[str]) -> str:
        if piece["address"]:
            return _code(piece["address"])
        return piece["code"] or f"\\{piece['markup']}"

    line = _PIECES.sub(shown, " ".join(text.split()))
    return re.sub(r"^(\d*)([#+.)-])", r"\1\\\2", line)  # the start of a heading or a list


def _code(text: str) -> str:
    """A file name may contain backticks. The marks around it have to be longer than those."""
    longest = max(map(len, re.findall("`+", text)), default=0)
    marks = "`" * (longest + 1)
    return f"{marks} {text} {marks}" if longest else f"`{text}`"
