"""Eval results on disk: one report per set of cases, and a log of every time any of them was scored.

Results that concern everybody are committed. Those for the user's own repositories, and those for the cases that
development may look at, stay in ``.local``.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from blast_radius.evals.datasets import Dataset
from blast_radius.models.domain import EvalReport, Model, Split
from blast_radius.paths import Paths


def load_reports(paths: Paths) -> list[EvalReport]:
    """Every report of this computer: other people's code first, then those with the most cases."""
    return _load(paths.published_evals) + _load(paths.local_evals)


def load_published(paths: Paths) -> list[EvalReport]:
    return _load(paths.published_evals)


def _load(folder: Path) -> list[EvalReport]:
    files = folder.glob("*.report.json") if folder.is_dir() else []
    reports = [EvalReport.model_validate_json(file.read_text(encoding="utf-8")) for file in files]
    return sorted(reports, key=lambda report: (report.dataset.origin != "public", -report.dataset.cases, report.id))


def save_report(paths: Paths, report: EvalReport) -> Path:
    public = report.dataset.origin != "own" and report.dataset.split != "dev"
    folder = paths.published_evals if public else paths.local_evals
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{report.id}.report.json"
    file.write_text(report.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n")
    return file


class LogEntry(Model):
    at: datetime
    dataset: str
    split: Split
    cases: int
    dataset_sha256: str
    config_hash: str
    embedding_digest: str
    code_commit: str
    code_dirty: bool


def _log(paths: Paths, dataset: Dataset) -> Path:
    # The name of a private repository has no place in a file that is committed.
    return (paths.local_evals if dataset.origin == "own" else paths.published_evals) / "runlog.jsonl"


def append_to_log(paths: Paths, dataset: Dataset, entry: LogEntry) -> None:
    file = _log(paths, dataset)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8", newline="\n") as log:
        log.write(entry.model_dump_json() + "\n")


def earlier_runs(paths: Paths, dataset: Dataset) -> list[LogEntry]:
    """Every time these cases have been scored, oldest first."""
    file = _log(paths, dataset)
    if not file.exists():
        return []
    entries = [LogEntry.model_validate_json(line) for line in file.read_text(encoding="utf-8").splitlines()]
    return [entry for entry in entries if (entry.dataset, entry.split) == (dataset.name, dataset.split)]
