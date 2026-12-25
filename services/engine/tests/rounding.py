"""A small case for the agent's tests: a ticket about rounding, four pieces of evidence and their labels.

E01  round_minor in server/money.py   has to change
E02  compute in server/fees.py        calls it, in line 12
E03  docs/rounding.md                 states the old rule
E04  Health in server/health.py       has nothing to do with it
"""

from __future__ import annotations

from blast_radius.models.domain import (
    Evidence,
    ImpactItem,
    NewName,
    PathStep,
    Plan,
    PlanStep,
    Risk,
    Role,
)

TICKET = "Payouts are a cent short\n\nHalf a cent has to be rounded up. The `fee_note` on the statement says so."

EVIDENCE = [
    Evidence(
        id="E01",
        file="server/money.py",
        symbol="round_minor",
        kind="function",
        start_line=10,
        end_line=14,
        relation="entry",
        hops=0,
        found_by=["lexical", "vector"],
        rank=1,
        path=[],
        snippet="def round_minor(value):\n    # Half a cent is dropped.\n    return int(value)",
    ),
    Evidence(
        id="E02",
        file="server/fees.py",
        symbol="compute",
        kind="function",
        start_line=8,
        end_line=20,
        relation="dependent",
        hops=1,
        found_by=["graph"],
        rank=2,
        path=[
            PathStep(file="server/money.py", symbol="round_minor", kind="function", line=10, via=None),
            PathStep(file="server/fees.py", symbol="compute", kind="function", line=12, via="CALLS"),
        ],
        snippet="def compute(amount, rate):\n...\n    return round_minor(amount * rate)",
    ),
    Evidence(
        id="E03",
        file="docs/rounding.md",
        symbol=None,
        kind="file",
        start_line=1,
        end_line=6,
        relation="entry",
        hops=0,
        found_by=["lexical"],
        rank=3,
        path=[],
        snippet="# Rounding\n\nHalf a cent is always dropped.",
    ),
    Evidence(
        id="E04",
        file="server/health.py",
        symbol="Health",
        kind="class",
        start_line=1,
        end_line=9,
        relation="entry",
        hops=0,
        found_by=["vector"],
        rank=5,
        path=[],
        snippet='class Health:\n    status = "ok"',
    ),
]

ROLES: dict[str, Role] = {"E01": "edit", "E02": "check", "E03": "edit", "E04": "unaffected"}


def impacts(**roles: Role) -> list[ImpactItem]:
    """The labels above, or others for some of the items: ``impacts(E03="unaffected")``."""
    return [
        ImpactItem(
            evidence_id=item.id,
            file=item.file,
            symbol=item.symbol,
            start_line=item.start_line,
            end_line=item.end_line,
            relation=item.relation,
            hops=item.hops,
            role=(ROLES | roles)[item.id],
            why=f"Reason for {item.id}.",
        )
        for item in EVIDENCE
    ]


def plan(
    *steps: tuple[str, str],
    new_names: tuple[str, ...] = (),
    risks: tuple[tuple[str, str], ...] = (),
    questions: tuple[str, ...] = (),
) -> Plan:
    """Steps and risks are written as ``("E01 E02", "What to do")``."""
    return Plan(
        steps=[PlanStep(n=n, action=action, evidence_ids=ids.split()) for n, (ids, action) in enumerate(steps, 1)],
        new_names=[NewName(name=name, purpose="") for name in new_names],
        risks=[Risk(text=text, evidence_id=id) for id, text in risks],
        questions=list(questions),
    )


GOOD_PLAN = plan(
    ("E01", "Round half a cent up in `round_minor`."),
    ("E03", "State the new rule in `docs/rounding.md`."),
    ("E02", "Check that `compute` still returns whole cents."),
    risks=(("E02", "Fees that `compute` returns may grow by a cent."),),
    questions=("From which day on does the new rule hold?",),
)
