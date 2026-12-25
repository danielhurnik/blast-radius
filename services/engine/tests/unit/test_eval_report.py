"""From outcomes to the published page: which cases count where, and that the sentences follow the numbers."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from blast_radius.errors import Invalid
from blast_radius.evals import command
from blast_radius.evals.datasets import Case, Dataset
from blast_radius.evals.report import RANKERS, Outcome, Provenance, make_report, signed
from blast_radius.evals.reports import LogEntry, append_to_log, earlier_runs, load_reports, save_report
from blast_radius.evals.tables import results_page, summary, with_summary
from blast_radius.graph.store import GraphReader
from blast_radius.models.domain import EvalReport, Origin, Split
from blast_radius.paths import Paths
from blast_radius.retrieval.config import default_config
from blast_radius.retrieval.embedder import Embedder
from blast_radius.retrieval.service import Retriever
from blast_radius.scripted import HashingEmbedder
from blast_radius.settings import Settings
from tests.repositories import add_commits, git, make_repository

FILES = [f"f{number}.py" for number in range(30)] + ["notes.md"]


def outcome(
    number: int, *, without: int | None, with_graph: int | None, localized: bool = False, expected: Sequence[str] = ()
) -> Outcome:
    """``without`` and ``with_graph`` are the positions of the one right file; None means that it is not found."""
    right = "right.py"

    def order(position: int | None) -> list[str]:
        return FILES[:20] if position is None else [*FILES[: position - 1], right, *FILES[position - 1 : 20]]

    return Outcome(
        case=Case(f"T{number}", f"Ticket {number}", "text", "p" * 40, "c" * 40, {right: 3, "logo.png": 0}),
        files=len(FILES) + 1,
        code=frozenset([right, *(file for file in FILES if file.endswith(".py"))]),
        expected=frozenset([right, *expected]),
        localized=localized,
        orders={
            **{ranker: order(with_graph if graph else without) for ranker, (_, graph) in RANKERS.items()},
            "churn": FILES,
        },
        start=right,
        reach={way: frozenset(expected) for way in ("dependents", "dependencies", "either", "similar", "same_folder")}
        if expected
        else {},
        sites_resolved=70,
        sites_total=100,
    )


def dataset(outcomes: Sequence[Outcome], *, origin: Origin = "public", split: Split = "all") -> Dataset:
    return Dataset("shop", "Shop", Path("shop.git"), origin, "issues", split, tuple(found.case for found in outcomes))


def provenance(*, scored_before: int = 0, parameters_changed: bool = False) -> Provenance:
    now = datetime(2026, 12, 25, 12, tzinfo=UTC)
    return Provenance(now, "a" * 40, False, "0123456789ab", 10, "embedder", "d" * 64, scored_before, parameters_changed)


def report(
    outcomes: Sequence[Outcome], *, split: Split = "all", scored_before: int = 0, parameters_changed: bool = False
) -> EvalReport:
    origin = provenance(scored_before=scored_before, parameters_changed=parameters_changed)
    return make_report(dataset(outcomes, split=split), outcomes, origin)


BETTER = [outcome(n, without=None, with_graph=3) for n in range(8)] + [outcome(8, without=1, with_graph=1)]
MIXED = [
    outcome(1, without=None, with_graph=2, localized=True),
    outcome(2, without=4, with_graph=None),
    outcome(3, without=1, with_graph=1),
    outcome(4, without=12, with_graph=9, expected=["f0.py"]),
]


def test_each_ranker_gets_a_row_and_the_question_comes_first() -> None:
    found = report(MIXED)
    everything = found.cuts[0]
    assert [cut.name for cut in found.cuts] == ["all", "not_localized", "code_only"]
    assert [cut.cases for cut in found.cuts] == [4, 3, 4]
    assert {row.ranker for row in everything.rows} == {*RANKERS, "churn", "random"}
    assert [contrast.primary for contrast in everything.contrasts] == [True, False, False]
    recall = {row.ranker: row.recall_at_10 for row in everything.rows}
    assert recall["hybrid"] == pytest.approx((0 + 1 + 1 + 0.5) / 4)
    assert recall["hybrid+graph"] == pytest.approx((1 + 0 + 1 + 1) / 4)


def test_code_files_are_picked_before_the_first_ten_are_counted() -> None:
    documents = [f"{number}.md" for number in range(10)]
    behind_documents = Outcome(
        case=Case("T1", "", "", "p" * 40, None, {"right.py": 1}),
        files=11,
        code=frozenset(["right.py"]),
        expected=frozenset(["right.py"]),
        localized=False,
        orders={ranker: [*documents, "right.py"] for ranker in (*RANKERS, "churn")},
        start="right.py",
        reach={},
        sites_resolved=0,
        sites_total=0,
    )
    found = {cut.name: cut.rows[0].recall_at_10 for cut in report([behind_documents]).cuts}
    assert found == {"all": 0, "code_only": 1}


def test_files_that_no_ranker_can_return_are_counted_but_not_scored() -> None:
    found = report(BETTER).dataset
    assert found.not_indexed == len(BETTER)
    assert found.expected_files_mean == 1


def test_a_clear_result_is_called_by_its_name() -> None:
    first = report(BETTER).statement[0]
    assert first.startswith("Following the code graph after the text search raised recall at 10 from 0.111 to 1.000")


def test_a_graph_that_hurts_is_called_that_too() -> None:
    worse = [outcome(n, without=3, with_graph=None) for n in range(8)]
    found = report(worse)
    assert found.cuts[0].contrasts[0].verdict == "worse"
    assert "lowered recall at 10 from 1.000 to 0.000" in found.statement[0]


def test_an_unclear_result_is_not_sold_as_a_trend() -> None:
    first, limit, *_ = report(MIXED).statement
    assert "contains zero, so these cases do not show that the graph helps, or that it hurts" in first
    assert limit.startswith("With 4 cases, a difference below about ")


def test_no_change_in_any_case() -> None:
    same = [outcome(n, without=n + 1, with_graph=n + 1) for n in range(3)]
    assert report(same).statement[0].endswith("changed recall at 10 in none of the 3 cases.")


@pytest.mark.parametrize(("without", "with_graph", "recall"), [(None, 3, "0.000 1.000"), (3, None, "1.000 0.000")])
def test_one_case_is_not_a_result(without: int | None, with_graph: int | None, recall: str) -> None:
    before, after = recall.split()
    assert report([outcome(1, without=without, with_graph=with_graph)]).statement[0] == (
        f"There is only one case, and it says nothing about others: its recall at 10 is {before} after the text search "
        f"and {after} after following the code graph."
    )


@pytest.mark.parametrize("found", [None, 1])
def test_an_interval_without_zero_is_not_sold_when_a_coin_could_have_done_it(found: int | None) -> None:
    """Four of eleven cases changed, all in one direction."""
    changed = [outcome(n, without=found, with_graph=None if found else 1) for n in range(4)]
    few = report([*changed, *(outcome(n, without=1, with_graph=1) for n in range(4, 11))])
    assert few.statement[0].endswith(
        "12.5% of the time, so these cases do not show that the graph helps, or that it hurts."
    )
    assert summary([few]).endswith("| no detectable difference |")
    counts = "0 / 7 / 4" if found else "4 / 7 / 0"
    assert f"| 0.125 | {counts} | no detectable difference |" in results_page([few], [])


def test_a_small_difference_does_not_vanish_in_rounding() -> None:
    """One file more, in one of sixty cases."""
    ten = [f"f{number}.py" for number in range(10)]
    one_more = outcome(0, without=11, with_graph=10, expected=ten[:9])
    found = report([one_more, *(outcome(n, without=1, with_graph=1) for n in range(1, 60))])
    first, limit, *_ = found.statement
    assert "moved recall at 10 from 0.998 to 1.000" in first
    assert limit == "With 60 cases, a difference below about 0.0025 would probably go unnoticed."
    assert "| 0.998 | 1.000 | +0.002 (0 to +0.005) |" in summary([found])


def test_a_p_value_is_never_printed_as_zero() -> None:
    many = report([outcome(n, without=None, with_graph=3) for n in range(20)])
    assert many.cuts[0].contrasts[0].p_value == 2 / 2**20
    assert "| < 0.001 | 20 / 0 / 0 | better |" in results_page([many], [])


def test_tickets_that_give_no_hint_are_reported_with_their_own_verdict() -> None:
    [sentence] = [said for said in report(MIXED).statement if "tickets" in said]
    assert sentence == (
        "An edited file or something defined in one is named in 1 of 4 tickets. For the rest, recall at 10 goes from "
        "0.833 to 0.667 with the graph: no detectable difference."
    )
    easy = [outcome(n, without=None, with_graph=None, localized=True) for n in range(3)]
    assert "so these cases say nothing about tickets that do not." in report(easy).statement[1]


def test_counts_of_one_are_not_plural() -> None:
    one = [
        outcome(1, without=12, with_graph=9, expected=["f0.py"]),
        outcome(2, without=1, with_graph=1, localized=True),
    ]
    for page in (results_page([report(one[:1])], []), results_page([report(one)], [])):
        assert not re.search(r"\b1 (?:\w+ )?(?:cases|files|tickets)\b", page.replace("1 of 1 cases", "")), page


@pytest.mark.parametrize(
    ("split", "before", "changed", "sentence"),
    [
        ("held-out", 0, False, "This is the first time that these cases have been scored."),
        ("held-out", 1, False, "These cases had been scored once before, always with the same parameters."),
        ("held-out", 3, True, "and the parameters were changed in between, so they are no longer unseen."),
        ("dev", 0, False, "the numbers say nothing about other tickets."),
    ],
)
def test_how_often_the_cases_were_used_is_said(split: Split, before: int, changed: bool, sentence: str) -> None:
    said = report(MIXED, split=split, scored_before=before, parameters_changed=changed).statement[-1]
    assert said.endswith(sentence)


def test_tables_and_readme() -> None:
    found = report(MIXED)
    assert "| Shop (issues) | 4 | 0.625 | 0.750 | +0.125" in summary([found]), "says who wrote the tickets"
    page = results_page([found], [])
    assert "### Only tickets that do not name an edited file or a symbol in one (3)" in page
    assert "| hybrid + graph | 0.750 |" in page
    document = "Before\n<!-- evals:start -->\nold\n<!-- evals:end -->\nafter\n"
    once = with_summary(document, [found])
    assert "old" not in once
    assert once.startswith("Before\n<!-- evals:start -->\n")
    assert with_summary(once, [found]) == once
    with pytest.raises(Invalid):
        with_summary("no place for it", [found])


def test_a_number_that_only_just_misses_zero_keeps_its_sign() -> None:
    shown = [signed(value) for value in (0.004, -0.0041, 0.0001, -0.0004, 0)]
    assert shown == ["+0.004", "\u22120.004", "+0.0001", "\u22120.0004", "0"]


@pytest.mark.parametrize(
    ("origin", "split", "committed"),
    [("public", "all", True), ("demo", "held-out", True), ("demo", "dev", False), ("own", "all", False)],
)
def test_only_results_that_concern_everybody_are_committed(
    tmp_path: Path, origin: Origin, split: Split, committed: bool
) -> None:
    paths = Paths(tmp_path)
    saved = make_report(dataset(MIXED, origin=origin, split=split), MIXED, provenance())
    assert (paths.published_evals in save_report(paths, saved).parents) is committed
    assert load_reports(paths) == [saved]


def test_the_log_counts_only_the_same_cases(tmp_path: Path) -> None:
    paths = Paths(tmp_path)
    used = dataset(MIXED, split="held-out")
    entry = LogEntry(
        at=datetime(2026, 12, 25, tzinfo=UTC),
        dataset="shop",
        split="held-out",
        cases=4,
        dataset_sha256=used.sha256,
        config_hash="0",
        embedding_digest="d",
        code_commit="a" * 40,
        code_dirty=False,
    )
    for name, split in (("shop", "held-out"), ("shop", "dev"), ("other", "held-out"), ("shop", "held-out")):
        append_to_log(paths, used, entry.model_copy(update={"dataset": name, "split": split}))
    assert len(earlier_runs(paths, used)) == 2


class _Engine:
    """As much of the services as a finished run is asked about."""

    def __init__(self, beta: float) -> None:
        config = default_config()
        self._config = config.model_copy(update={"graph": config.graph.model_copy(update={"beta": beta})})

    async def retriever(self) -> Retriever:
        return Retriever(cast(GraphReader, None), HashingEmbedder(), self._config)

    async def embedder(self) -> Embedder:
        return HashingEmbedder()


@pytest.fixture
def scored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Awaitable[EvalReport]]:
    """The command itself, with made-up outcomes in place of the scoring."""
    used = dataset(MIXED, origin="own")

    async def run(*, beta: float = 0.5, meanwhile: Callable[[], None] = lambda: None) -> EvalReport:
        @asynccontextmanager
        async def started(*_: object, **__: object) -> AsyncIterator[_Engine]:
            yield _Engine(beta)

        async def load(*_: object, **__: object) -> list[Dataset]:
            return [used]

        async def measured(*_: object) -> dict[str, list[Outcome]]:
            meanwhile()
            return {used.name: MIXED}

        monkeypatch.setattr(command, "without_the_page", started)
        monkeypatch.setattr(command, "_load", load)
        monkeypatch.setattr(command, "measure", measured)
        [found] = await command.run(Settings(), Paths(tmp_path), ["shop"], dev=False, say=lambda _: None)
        return found

    return run


async def test_parameters_that_were_changed_and_changed_back_were_not_always_the_same(
    scored: Callable[..., Awaitable[EvalReport]],
) -> None:
    assert not (await scored(beta=0.5)).parameters_changed
    assert (await scored(beta=0.9)).parameters_changed
    for before in (2, 3):
        back = await scored(beta=0.5)
        assert (back.scored_before, back.parameters_changed) == (before, True)


async def test_a_commit_during_the_run_does_not_get_the_credit(
    scored: Callable[..., Awaitable[EvalReport]], tmp_path: Path
) -> None:
    """Scoring can take an hour, and it uses the code that was there when it began."""
    name = "services/engine/src/walk.py"
    source = make_repository(tmp_path, {name: "old"}) / name
    source.parent.mkdir(parents=True)
    source.write_text("old", encoding="utf-8")
    measured = git(tmp_path, "rev-parse", "HEAD")

    def commit() -> None:
        source.write_text("new", encoding="utf-8")
        add_commits(tmp_path, {name: "new"})

    found = await scored(meanwhile=commit)
    assert (found.code_commit, found.code_dirty) == (measured, False)
