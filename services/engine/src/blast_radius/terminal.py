"""How a run looks in a terminal. One plain line per event, so that it also reads well in a log file."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from blast_radius.agent.brief import count
from blast_radius.models.domain import CriticReport, RankedFile, RunSummary
from blast_radius.models.events import (
    AnalysisReady,
    CriticReported,
    EntryPointsFound,
    LlmFinished,
    PlanReady,
    RingFound,
    RunCancelled,
    RunEvent,
    RunFailed,
    RunFinished,
    RunQueued,
    RunResumed,
    RunStarted,
    SignoffDecided,
    SignoffRequested,
)

_DIRECTION = {"dependent": "depend on them", "dependency": "are used by them", "entry": "match the ticket"}
_WHO = {"human": "a person", "cli": "the command line", "autopilot": "the demo's autopilot", "a2a": "another agent"}


_CODES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
"""What a terminal obeys instead of printing it: moving the cursor, hiding text, writing from right to left."""


def printable(text: str) -> str:
    """The same text with such codes made visible. Line breaks and tabs stay."""
    return _CODES.sub(lambda code: f"<{ord(code[0]):02X}>", text)


def event_line(event: RunEvent) -> str | None:
    """None for events that only the page has a use for."""
    match event:
        case RunQueued():
            return f"waiting, {event.ahead} ahead" if event.ahead else None
        case RunStarted():
            return f"run {event.run_id} on {event.snapshot} with {event.model}"
        case RunResumed(reason="restart"):
            return f"continues at '{event.step}' after a restart"
        case EntryPointsFound():
            return f"places to start    {_files(event.files)}"
        case RingFound():
            return f"{event.hops} away, {_DIRECTION[event.relation]}: {_files(event.files)}"
        case LlmFinished(step="analyse"):
            return None  # One call for every piece of code. The line about the roles sums them up.
        case LlmFinished():
            speed = f", {event.tokens_per_second:.0f} tokens/s" if event.tokens_per_second else ""
            return f"model: {event.input_tokens} tokens read, {event.output_tokens} written{speed}"
        case AnalysisReady():
            roles = Counter(impact.role for impact in event.impacts)
            return (
                f"judged: {roles['edit']} most likely to change, {roles['check']} worth checking, "
                f"{roles['unaffected']} not affected"
            )
        case PlanReady():
            return f"plan with {count(len(event.plan.steps), 'step')}"
        case CriticReported():
            return check_line(event.report)
        case SignoffRequested():
            return f"waiting for a decision on brief {event.brief_sha256[:12]}"
        case SignoffDecided():
            verdict = "approved" if event.decision == "approve" else f"sent back: {event.feedback}"
            return f"{verdict} (by {_WHO.get(event.actor_kind, event.actor_kind)})"
        case RunFinished():
            return f"{event.outcome} after {event.ms / 1000:.0f} s"
        case RunFailed():
            return f"failed: {event.error}"
        case RunCancelled():
            return "cancelled"
        case _:
            return None


def check_line(report: CriticReport) -> str:
    names = f"check: {report.names_verified} of {report.names_checked} names exist"
    blocking = [finding.message for finding in report.findings if finding.severity == "blocking"]
    if not blocking:
        return f"{names}, plan accepted"
    what_now = "sent back" if report.action == "revise" else "gave up"
    return f"{names}, {what_now}: {'; '.join(blocking)}"


def run_line(run: RunSummary) -> str:
    return f"{run.id}  {run.status:<17} {run.created_at:%Y-%m-%d %H:%M}  {run.title}"


def _files(files: Iterable[RankedFile], limit: int = 4) -> str:
    names = [file.file for file in files]
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return ", ".join(names[:limit]) + more
