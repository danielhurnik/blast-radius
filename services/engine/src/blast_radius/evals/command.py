"""``blast eval``: loads the cases, starts Neo4j and Ollama, scores every ranker and writes the reports."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from blast_radius.agent.prompts import PROMPT_VERSION
from blast_radius.errors import Invalid
from blast_radius.evals.datasets import Dataset, ledger, own, public, sources
from blast_radius.evals.judgement import JudgementReport, judge_all
from blast_radius.evals.report import Outcome, Provenance, make_report
from blast_radius.evals.reports import LogEntry, append_to_log, earlier_runs, save_judgement, save_report
from blast_radius.evals.run import measure
from blast_radius.evals.tables import write_tables
from blast_radius.ingest.gitsource import GitRepository
from blast_radius.models.domain import EvalReport, Split
from blast_radius.paths import Paths
from blast_radius.runtime.stack import without_the_page
from blast_radius.services import Services
from blast_radius.settings import Settings

Say = Callable[[str], None]

_ENGINE = "services/engine/src/"


def recognise(paths: Paths, wanted: Sequence[str]) -> list[str | Path]:
    """What was typed, as names of the sets that come with the project and as folders of other repositories."""
    known = ["ledger", *sources(paths)]
    found: list[str | Path] = []
    for word in dict.fromkeys(wanted or ["ledger"]):
        if word not in known and not Path(word).is_dir():
            raise Invalid(f"{word} is neither a folder nor one of {', '.join(known)}.")
        found.append(word if word in known else Path(word).resolve())
    return found


async def _load(paths: Paths, wanted: Sequence[str | Path], *, dev: bool) -> list[Dataset]:
    datasets: list[Dataset] = []
    for name in wanted:
        if name == "ledger":
            split: Split = "dev" if dev else "held-out"
            datasets += await ledger(paths, split)
        elif dev:
            raise Invalid("Only the demo repository has cases that are meant for development.")
        elif isinstance(name, Path):
            datasets.append(await own(name))
        else:
            datasets.append(await public(paths, name))
    return datasets


async def run(
    settings: Settings, paths: Paths, wanted: Sequence[str | Path], *, dev: bool, say: Say
) -> list[EvalReport]:
    datasets = await _load(paths, wanted, dev=dev)
    for dataset in datasets:
        say(f"{dataset.title}: {len(dataset.cases)} cases")
    publish = any(dataset.origin != "own" and dataset.split != "dev" for dataset in datasets)
    if publish:
        write_tables(paths)  # if the README has lost the place for them, this says so before an hour of work
    code = await _state_of_the_engine(paths.root)  # now, because somebody may go on working while this runs
    async with without_the_page(settings, paths, say=say) as services:
        outcomes = await measure(services, datasets, say)
        reports = [await _finish(services, paths, dataset, outcomes[dataset.name], code) for dataset in datasets]
    if publish:
        write_tables(paths)
    return reports


async def run_judgement(
    settings: Settings, paths: Paths, wanted: Sequence[str | Path], *, dev: bool, say: Say
) -> list[JudgementReport]:
    """The same cases, but it is the model that is measured."""
    datasets = await _load(paths, wanted, dev=dev)
    commit, dirty = await _state_of_the_engine(paths.root)
    async with without_the_page(settings, paths, say=say) as services:
        judged = await judge_all(services, datasets, say)
        config, embedder = (await services.retriever()).config, await services.embedder()
        model, digest = services.chat.name, await services.chat.digest()
    reports = []
    for dataset in datasets:
        now = datetime.now(UTC)
        report = JudgementReport(
            id=dataset.name,
            title=dataset.title,
            ticket_source=dataset.ticket_source,
            created_at=now,
            code_commit=commit,
            code_dirty=dirty,
            config_hash=config.hash,
            model=model,
            model_digest=digest,
            prompt_version=PROMPT_VERSION,
            scored_before=len(earlier_runs(paths, dataset, judged=True)),
            cases=judged[dataset.name],
        )
        if dataset.split != "dev":
            entry = LogEntry(
                at=now,
                dataset=dataset.name,
                split=dataset.split,
                cases=len(report.cases),
                dataset_sha256=dataset.sha256,
                config_hash=config.hash,
                embedding_digest=embedder.digest,
                code_commit=commit,
                code_dirty=dirty,
                judged_by=f"{model} {digest}, prompts {PROMPT_VERSION}",
            )
            append_to_log(paths, dataset, entry)
        save_judgement(paths, report, publish=dataset.origin != "own" and dataset.split != "dev")
        reports.append(report)
    write_tables(paths)
    return reports


async def _finish(
    services: Services, paths: Paths, dataset: Dataset, outcomes: list[Outcome], code: tuple[str, bool]
) -> EvalReport:
    if not outcomes:
        raise Invalid(f"None of the files edited in the cases of {dataset.title} is indexed.")
    config = (await services.retriever()).config
    embedder = await services.embedder()
    commit, dirty = code
    now = datetime.now(UTC)
    earlier = earlier_runs(paths, dataset) if dataset.split != "dev" else []
    append_to_log(
        paths,
        dataset,
        LogEntry(
            at=now,
            dataset=dataset.name,
            split=dataset.split,
            cases=len(outcomes),
            dataset_sha256=dataset.sha256,
            config_hash=config.hash,
            embedding_digest=embedder.digest,
            code_commit=commit,
            code_dirty=dirty,
        ),
    )
    report = make_report(
        dataset,
        outcomes,
        Provenance(
            created_at=now,
            code_commit=commit,
            code_dirty=dirty,
            config_hash=config.hash,
            seed_files=config.graph.seed_files,
            embedding_model=embedder.model,
            embedding_digest=embedder.digest,
            scored_before=len(earlier),
            parameters_changed=any(entry.config_hash != config.hash for entry in earlier),
        ),
    )
    save_report(paths, report)
    return report


async def _state_of_the_engine(root: Path) -> tuple[str, bool]:
    """The commit this project is at, and whether any source file of the engine is different from that commit."""
    try:
        git = await GitRepository.open(str(root))
    except Invalid:
        return "no git repository", True
    head = await git.resolve("HEAD")
    committed = {entry.path: entry.blob for entry in await git.tree(head) if entry.path.startswith(_ENGINE)}
    present = {
        file.relative_to(root).as_posix(): _blob_id(file.read_bytes())
        for file in (root / _ENGINE).rglob("*")
        if file.is_file() and "__pycache__" not in file.parts
    }
    return head, committed != present


def _blob_id(content: bytes) -> str:
    """The name git gives to a file with this content."""
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()
