"""Asks every ranker every question. Each commit is indexed, used for all cases that start from it, and deleted."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from blast_radius.evals.datasets import Case, Dataset, same_snapshot
from blast_radius.evals.report import RANKERS, Outcome
from blast_radius.graph import queries as q
from blast_radius.graph.store import GraphReader
from blast_radius.ingest.filenames import CODE
from blast_radius.ingest.gitsource import GitRepository
from blast_radius.ingest.ir import MODULE
from blast_radius.models.domain import SnapshotSummary
from blast_radius.retrieval.service import Retriever
from blast_radius.retrieval.text import ticket_terms
from blast_radius.services import Services


@dataclass(frozen=True, slots=True)
class _Place:
    """One indexed commit."""

    snapshot: SnapshotSummary
    files: frozenset[str]
    code: frozenset[str]
    churn: list[str]
    """Files by how many commits have touched them so far, most first."""


async def measure(
    services: Services, datasets: Sequence[Dataset], say: Callable[[str], None]
) -> dict[str, list[Outcome]]:
    """Outcomes by name of the dataset. A case none of whose files is indexed has no outcome."""
    retriever = await services.retriever()
    outcomes: dict[str, list[Outcome]] = {dataset.name: [] for dataset in datasets}
    groups = same_snapshot(datasets)
    for number, ((repository, commit), questions) in enumerate(groups.items(), start=1):
        say(f"{number:>4} of {len(groups)}  {repository.stem} at {commit[:10]}")
        git = await GitRepository.open(str(repository))
        async with services.temporary_snapshot(repository, commit) as snapshot:
            place = await _survey(services.graph, git, snapshot)
            for dataset, case in questions:
                if not place.files.isdisjoint(case.edited):
                    outcomes[dataset.name].append(await _ask(services.graph, retriever, place, case))
    return outcomes


async def _survey(graph: GraphReader, git: GitRepository, snapshot: SnapshotSummary) -> _Place:
    rows = await graph.read(q.FILES, repo=snapshot.id)
    touched = await git.change_counts(snapshot.commit)
    files = frozenset(row["path"] for row in rows)
    return _Place(
        snapshot=snapshot,
        files=files,
        code=frozenset(row["path"] for row in rows if row["language"] in CODE),
        churn=sorted(files, key=lambda file: (-touched.get(file, 0), file)),
    )


async def _ask(graph: GraphReader, retriever: Retriever, place: _Place, case: Case) -> Outcome:
    repo = place.snapshot.id
    expected = place.files.intersection(case.edited)
    symbols = await graph.read(q.SYMBOLS_OF_FILES, repo=repo, files=sorted(expected))
    found = {
        "lexical": await retriever.lexical(repo, ticket_terms(case.ticket)),
        "vector": await retriever.vector(repo, case.ticket, chunks=place.snapshot.chunks),
    }
    orders = {
        ranker: (await retriever.rank(repo, [found[channel] for channel in channels], graph=with_graph)).files
        for ranker, (channels, with_graph) in RANKERS.items()
    }
    start = max(expected, key=lambda file: (case.edited[file], file))
    return Outcome(
        case=case,
        files=len(place.files),
        code=place.code,
        expected=expected,
        localized=names_the_answer(case.ticket, expected, {row["name"] for row in symbols}),
        orders={**orders, "churn": place.churn},
        start=start,
        reach=await _reach(graph, place, start, retriever.config.graph.hops) if len(expected) > 1 else {},
        sites_resolved=place.snapshot.sites_resolved,
        sites_total=place.snapshot.sites_total,
    )


def names_the_answer(ticket: str, files: Iterable[str], symbols: Iterable[str]) -> bool:
    """Whether a ticket contains the name of an edited file, without its ending, or of a symbol defined in one.

    Upper and lower case count as the same, so that `Payout` in a sentence matches a class of that name. Names of one
    or two letters are ignored, because they are words of every language.
    """
    words = {word.lower() for word in re.findall(r"\w+", ticket)}
    if any(len(symbol) > 2 and symbol.lower() in words for symbol in symbols):
        return True
    stems = {PurePosixPath(file).name.partition(".")[0] for file in files}
    return any(re.search(rf"(?<!\w){re.escape(stem)}(?!\w)", ticket, re.IGNORECASE) for stem in stems if len(stem) > 2)


async def _reach(graph: GraphReader, place: _Place, start: str, hops: int) -> dict[str, frozenset[str]]:
    """Files that can be found from one edited file, by the graph and by two ways that need no graph."""
    repo = place.snapshot.id
    own = [row["id"] for row in await graph.read(q.SYMBOLS_OF_FILES, repo=repo, files=[start])]
    symbols = [{"file": start, "symbol": symbol} for symbol in (*own, f"{repo}::{start}::{MODULE}")]
    files = [{"file": start, "file_id": f"{repo}::{start}", "names": []}]

    async def follow(relation: str) -> frozenset[str]:
        rows = await graph.read(q.expand_symbols(relation, hops), seeds=symbols, decay=1.0)
        rows += await graph.read(q.expand_files(relation, hops), seeds=files, decay=1.0)
        return frozenset(row["file"] for row in rows)

    dependents, dependencies = await follow("dependent"), await follow("dependency")
    either = dependents | dependencies
    # As many files as the graph gave, or the longer list would win for its length alone.
    similar = await graph.read(q.SIMILAR_FILES, repo=repo, file=start, limit=len(either))
    folder = PurePosixPath(start).parent
    return {
        "dependents": dependents,
        "dependencies": dependencies,
        "either": either,
        "similar": frozenset(row["file"] for row in similar),
        "same_folder": frozenset(
            file for file in place.files if PurePosixPath(file).parent == folder and file != start
        ),
    }
