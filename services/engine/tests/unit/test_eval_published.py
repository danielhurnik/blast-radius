"""What is committed: the cases of the demo repository, and tables that say what the reports say."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from blast_radius.evals.datasets import ledger
from blast_radius.evals.reports import load_judgements, load_published
from blast_radius.evals.tables import results_page, with_summary, write_tables
from blast_radius.models.domain import Split
from blast_radius.paths import Paths, find_root


@pytest.fixture
def paths() -> Paths:
    return Paths(find_root())


@pytest.mark.parametrize(
    ("split", "mix"),
    [
        ("dev", {"one-file": 3, "contract": 2, "cross-cutting": 2, "indirect": 1}),
        ("held-out", {"one-file": 8, "contract": 5, "cross-cutting": 4, "indirect": 3}),
    ],
)
async def test_the_demo_repository_has_the_mix_that_was_declared_first(
    paths: Paths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, split: Split, mix: dict[str, int]
) -> None:
    monkeypatch.setattr(Paths, "datasets", tmp_path)
    plain, developer = await ledger(paths, split)
    assert Counter(case.kind_of_change for case in plain.cases) == mix
    assert (plain.name, developer.name) == ("ledger", "ledger-developer")
    for one, other in zip(plain.cases, developer.cases, strict=True):
        assert (one.id, one.edited) == (other.id, other.edited)
        assert one.ticket != other.ticket
        assert one.edited
        assert all(lines > 0 for lines in one.edited.values())


def test_the_published_tables_are_made_from_the_reports(paths: Paths) -> None:
    reports = load_published(paths)
    readme = (paths.root / "README.md").read_text(encoding="utf-8")
    assert with_summary(readme, reports) == readme, "run `npm run eval`, or put the block back as it was"
    judgements = load_judgements(paths)
    if reports:
        assert (paths.published_evals / "README.md").read_text(encoding="utf-8") == results_page(reports, judgements)


def test_tables_can_be_written_before_there_is_a_result(tmp_path: Path) -> None:
    paths = Paths(tmp_path)
    readme = tmp_path / "README.md"
    readme.write_text("Before\n<!-- evals:start -->\nold\n<!-- evals:end -->\nAfter\n", encoding="utf-8")
    write_tables(paths)
    written = readme.read_text(encoding="utf-8")
    assert written.startswith("Before\n<!-- evals:start -->\n\n| Cases from |")
    assert written.endswith("|\n<!-- evals:end -->\nAfter\n")
    assert "old" not in written
    assert (paths.published_evals / "README.md").is_file()
