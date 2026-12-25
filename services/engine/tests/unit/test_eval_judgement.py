from __future__ import annotations

from datetime import UTC, datetime

import pytest

from blast_radius.evals.judgement import Judged, JudgementReport, PlanEnd, right_pairs
from blast_radius.evals.tables import on_the_model


def case(search: str, product: str, *, marked: str = "", dismissed: str = "", plan: PlanEnd = "at once") -> Judged:
    """``x`` is a right piece and ``.`` one that the commit did not edit."""
    lists = [[letter == "x" for letter in order] for order in (search, product, marked, dismissed)]
    return Judged(id="1", search=lists[0], product=lists[1], marked=lists[2], dismissed=lists[3], plan=plan, ms=20_000)


def report(*cases: Judged) -> JudgementReport:
    return JudgementReport(
        id="shop",
        title="Shop",
        ticket_source="issues",
        created_at=datetime(2026, 12, 25, tzinfo=UTC),
        code_commit="c" * 40,
        code_dirty=False,
        config_hash="0" * 12,
        model="small:4b",
        model_digest="d" * 64,
        prompt_version="1",
        scored_before=0,
        cases=list(cases),
    )


@pytest.mark.parametrize(
    ("order", "share"), [("x.", 1), (".x", 0), ("x..", 1), (".x.", 0.5), ("x.x.", 0.75), ("..xx", 0)]
)
def test_the_share_of_pairs_in_the_right_order(order: str, share: float) -> None:
    assert right_pairs([letter == "x" for letter in order]) == share


def test_only_cases_with_something_to_put_in_order_are_compared() -> None:
    found = report(case(".x.", "x.."), case("...", "..."), case("xx", "xx"), case("x..", ".x."))
    assert len(found.comparable) == 2
    assert found.pairs == (0.75, 0.75)
    assert (found.difference.wins, found.difference.losses) == (1, 1)
    assert found.first_is_right == (0.5, 0.5)


def test_a_model_that_is_always_right_is_better() -> None:
    found = report(*[case("..x", "x..")] * 8)
    assert (found.difference.mean_difference, found.difference.verdict) == (1, "better")
    assert found.difference.p_value == 2 / 2**8


def test_the_table_says_what_the_cases_say() -> None:
    cases = [
        case("..x", ".x.", marked=".x", dismissed="."),
        case("x..", "x..", marked="x.", dismissed="x...", plan="after a correction"),
        case(".x.", ".x.", plan="no plan"),
        case("...", "...", marked=".", dismissed="..", plan="never"),
    ]
    table = on_the_model([report(*cases)])
    assert "| Shop | 3 of 4 | 50% | 67% | +16.7 (0.0 to +50.0) | no detectable difference |" in table
    assert "| Shop | 33% | 33% | 40% | 14% | 1 / 1 / 2 of 4 | 20 s |" in table
    assert "small:4b `dddddddddddd`, prompts `1`" in table
