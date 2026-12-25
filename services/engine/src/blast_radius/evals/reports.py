"""Eval results on disk: one report per set of cases, and a log of every time any of them was scored.

Results that concern everybody are committed. Those for the user's own repositories, and those for the cases that
development may look at, stay in ``.local``.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from blast_radius.evals.datasets import Dataset
from blast_radius.evals.judgement import JudgementReport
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


def load_judgements(paths: Paths) -> list[JudgementReport]:
    """Published ones only, in the order of the other reports."""
    files = {file.name.partition(".")[0]: file for file in paths.published_evals.glob("*.judgement.json")}
    order = [report.id for report in load_published(paths)]
    return [
        JudgementReport.model_validate_json(files[id].read_text(encoding="utf-8"))
        for id in sorted(files, key=lambda id: (order.index(id) if id in order else len(order), id))
    ]


def save_judgement(paths: Paths, report: JudgementReport, *, publish: bool) -> None:
    folder = paths.published_evals if publish else paths.local_evals
    folder.mkdir(parents=True, exist_ok=True)
    text = report.model_dump_json(indent=1) + "\n"
    (folder / f"{report.id}.judgement.json").write_text(text, encoding="utf-8", newline="\n")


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
    judged_by: str | None = None
    """Model and version of the prompts, if it was the model that was measured and not the search."""


def _log(paths: Paths, dataset: Dataset) -> Path:
    # The name of a private repository has no place in a file that is committed.
    return (paths.local_evals if dataset.origin == "own" else paths.published_evals) / "runlog.jsonl"


def append_to_log(paths: Paths, dataset: Dataset, entry: LogEntry) -> None:
    file = _log(paths, dataset)
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("a", encoding="utf-8", newline="\n") as log:
        log.write(entry.model_dump_json() + "\n")


def earlier_runs(paths: Paths, dataset: Dataset, *, judged: bool = False) -> list[LogEntry]:
    """Every time these cases have been scored, oldest first: for the search, or for the model."""
    file = _log(paths, dataset)
    if not file.exists():
        return []
    entries = [LogEntry.model_validate_json(line) for line in file.read_text(encoding="utf-8").splitlines()]
    return [
        entry
        for entry in entries
        if (entry.dataset, entry.split, entry.judged_by is not None) == (dataset.name, dataset.split, judged)
    ]
