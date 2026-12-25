"""One line per event, in words."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from blast_radius.models.domain import CriticFinding, CriticReport, Plan, RankedFile
from blast_radius.models.events import (
    AnalysisReady,
    CriticReported,
    EntryPointsFound,
    LlmDelta,
    LlmFinished,
    PlanReady,
    RingFound,
    RunEvent,
    RunFailed,
    RunFinished,
    RunQueued,
    RunResumed,
    SignoffDecided,
    StepStarted,
)
from blast_radius.terminal import event_line, printable
from tests.rounding import impacts

BASE: dict[str, Any] = {"seq": 1, "run_id": "r1", "ts": datetime(2026, 12, 24, tzinfo=UTC)}


def files(*names: str) -> list[RankedFile]:
    return [
        RankedFile(
            rank=rank,
            file=name,
            language="python",
            is_test=False,
            score=1,
            seed_score=1,
            graph_score=0,
            relation="entry",
            hops=0,
            found_by=["lexical"],
            symbols=[],
            path=[],
        )
        for rank, name in enumerate(names, 1)
    ]


def check(*problems: str, action: str = "accept") -> CriticReport:
    return CriticReport.model_validate(
        {
            "revision": 1,
            "attempt": 1,
            "passed": not problems,
            "names_checked": 5,
            "names_verified": 5 - len(problems),
            "citations": 3,
            "dependents_total": 0,
            "dependents_examined": 0,
            "findings": [
                CriticFinding(code="unknown_name", severity="blocking", message=problem) for problem in problems
            ],
            "action": action,
        }
    )


DECIDED: dict[str, Any] = {"claimed_name": "", "revision": 1, "audit_hash": "0" * 64}


@pytest.mark.parametrize(
    ("event", "line"),
    [
        (RunQueued(**BASE, ahead=0), None),
        (RunQueued(**BASE, ahead=2), "waiting, 2 ahead"),
        (RunResumed(**BASE, reason="restart", step="plan"), "continues at 'plan' after a restart"),
        (RunResumed(**BASE, reason="signoff", step="plan"), None),
        (EntryPointsFound(**BASE, files=files("a.py", "b.py"), terms=[]), "places to start    a.py, b.py"),
        (
            RingFound(**BASE, relation="dependent", hops=1, files=files("1", "2", "3", "4", "5", "6")),
            "1 away, depend on them: 1, 2, 3, 4 and 2 more",
        ),
        (
            LlmFinished(**BASE, step="plan", input_tokens=10, output_tokens=5, tokens_per_second=61.6, ms=1),
            "model: 10 tokens read, 5 written, 62 tokens/s",
        ),
        (
            LlmFinished(**BASE, step="plan", input_tokens=10, output_tokens=5, tokens_per_second=None, ms=1),
            "model: 10 tokens read, 5 written",
        ),
        (LlmFinished(**BASE, step="analyse", input_tokens=9, output_tokens=5, tokens_per_second=60, ms=1), None),
        (
            AnalysisReady(**BASE, revision=1, impacts=[*impacts(), impacts()[0]]),
            "judged: 3 most likely to change, 1 worth checking, 1 not affected",
        ),
        (
            PlanReady(**BASE, revision=1, attempt=1, plan=Plan(steps=[], new_names=[], risks=[], questions=[])),
            "plan with 0 steps",
        ),
        (CriticReported(**BASE, report=check()), "check: 5 of 5 names exist, plan accepted"),
        (
            CriticReported(**BASE, report=check("`x.py` does not exist.", action="revise")),
            "check: 4 of 5 names exist, sent back: `x.py` does not exist.",
        ),
        (
            CriticReported(**BASE, report=check("`x.py` does not exist.", action="give_up")),
            "check: 4 of 5 names exist, gave up: `x.py` does not exist.",
        ),
        (
            SignoffDecided(**BASE, **DECIDED, decision="approve", feedback="", actor_kind="autopilot"),
            "approved (by the demo's autopilot)",
        ),
        (
            SignoffDecided(**BASE, **DECIDED, decision="bounce", feedback="Too short.", actor_kind="human"),
            "sent back: Too short. (by a person)",
        ),
        (RunFinished(**BASE, outcome="approved", ms=48_400), "approved after 48 s"),
        (RunFailed(**BASE, step="plan", error="Ollama stopped."), "failed: Ollama stopped."),
        (LlmDelta(**BASE, step="plan", text="{"), None),
        (StepStarted(**BASE, step="plan", revision=1, attempt=1), None),
    ],
    ids=lambda value: getattr(value, "type", None),
)
def test_a_line_says_what_has_happened(event: RunEvent, line: str | None) -> None:
    assert event_line(event) == line


def test_text_from_outside_cannot_give_orders_to_the_terminal() -> None:
    assert printable("a.py\x1b[2K\rapproved") == "a.py<1B>[2K<0D>approved"
    assert printable("safe\u202eyp.exe") == "safe<202E>yp.exe"
    assert printable("Součet → haléře\n\tdruhý řádek") == "Součet → haléře\n\tdruhý řádek"
