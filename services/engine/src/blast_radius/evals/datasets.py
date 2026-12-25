"""Loads the eval cases: the demo repository's tickets, the three public repositories, or the user's own history.

Nothing here goes online. The public repositories and the issue texts are fetched by ``npm run eval:fetch``.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from blast_radius.canonical import sha256_of, sha256_text
from blast_radius.demo.repository import build_ledger
from blast_radius.demo.tickets import all_tickets
from blast_radius.errors import Invalid, NotFound, Unavailable
from blast_radius.evals.commits import count_reasons, edited_files, ticket_of, why_not
from blast_radius.ingest.gitsource import Commit, GitRepository
from blast_radius.models.domain import Origin, Split
from blast_radius.paths import Paths

FROM_HISTORY = 60
"""How many cases are taken from a commit history, counting back from the pinned commit."""
_LOOK_BACK = 2_000


@dataclass(frozen=True, slots=True)
class Case:
    id: str
    title: str
    """Shown in the report. For public repositories only the id, because their texts are not ours to publish."""
    ticket: str
    parent: str
    commit: str | None
    """None for a pull request, which is known by its diff."""
    edited: dict[str, int]
    """Files that existed before and were edited, with the number of changed lines."""
    kind_of_change: str | None = None


@dataclass(frozen=True, slots=True)
class Dataset:
    name: str
    title: str
    repository: Path
    origin: Origin
    ticket_source: str
    split: Split
    cases: tuple[Case, ...]
    excluded: dict[str, int] = field(default_factory=dict)

    @property
    def sha256(self) -> str:
        return sha256_of([_entry(case) for case in self.cases])


def _entry(case: Case) -> dict[str, Any]:
    """A case without any text, as it is committed."""
    return {
        "id": case.id,
        "parent": case.parent,
        "commit": case.commit,
        "edited": sorted(case.edited),
        "ticket_sha256": sha256_text(case.ticket),
    }


# ---------------------------------------------------------------------------------------------------------------------
# The demo repository
# ---------------------------------------------------------------------------------------------------------------------

_WORDINGS = {"plain": "as somebody would report them", "developer": "as a developer would write them"}


async def ledger(paths: Paths, split: Split) -> list[Dataset]:
    """The same cases twice, once for each wording of the tickets."""
    repository = paths.datasets / "ledger.git"
    await asyncio.to_thread(build_ledger, paths, repository, "--bare")
    git = await GitRepository.open(str(repository))
    lock = json.loads((paths.fixture / "cases.lock.json").read_text(encoding="utf-8"))
    tickets = all_tickets(paths)
    chosen = [case for case in lock["cases"] if case["split"] == split]
    lines = [await git.changed_lines(case["parent"], case["commit"]) for case in chosen]
    return [
        Dataset(
            name="ledger" if wording == "plain" else f"ledger-{wording}",
            title=f"Larkspur Ledger, tickets {described}",
            repository=repository,
            origin="demo",
            ticket_source="written before the change, by this project",
            split=split,
            cases=tuple(
                Case(
                    id=case["ticket"],
                    title=tickets[case["ticket"]].title,
                    ticket=getattr(tickets[case["ticket"]], wording),
                    parent=case["parent"],
                    commit=case["commit"],
                    edited={file: changed.get(file, 0) for file in case["expected_files"]},
                    kind_of_change=case["kind_of_change"],
                )
                for case, changed in zip(chosen, lines, strict=True)
            ),
        )
        for wording, described in _WORDINGS.items()
    ]


# ---------------------------------------------------------------------------------------------------------------------
# Public repositories
# ---------------------------------------------------------------------------------------------------------------------


def sources(paths: Paths) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = json.loads((paths.eval_datasets / "sources.json").read_text(encoding="utf-8"))
    return found


async def public(paths: Paths, name: str) -> Dataset:
    """Compared with the committed list of cases, so that the numbers of two computers are about the same thing."""
    source = sources(paths)[name]
    repository = paths.datasets / f"{name}.git"
    if not repository.is_dir():
        raise Unavailable(f"{source['title']} has not been fetched. `npm run eval:fetch` gets it from GitHub.")
    git = await GitRepository.open(str(repository))
    if source["tickets"] == "swe-bench":
        dataset = await _from_swe_bench(paths, name, source["title"], git)
    else:
        dataset = await _from_history(git, source["commit"], name=name, title=source["title"], origin="public")
    _compare_with_manifest(paths.eval_datasets / f"{name}.cases.json", dataset, source)
    return dataset


async def _from_swe_bench(paths: Paths, name: str, title: str, git: GitRepository) -> Dataset:
    file = paths.datasets / "swebench" / f"{name}.json"
    if not file.is_file():
        raise Unavailable(f"The issue texts for {title} are missing. `npm run eval:fetch` gets them.")
    cases: list[Case] = []
    reasons: list[str | None] = []
    for row in sorted(json.loads(file.read_text(encoding="utf-8")), key=lambda row: row["created_at"]):
        parent = await git.resolve(row["base_commit"])
        existing = {entry.path for entry in await git.tree(parent)}
        edited = {
            path: n for path, n in lines_in_patch(row["patch"] + "\n" + row["test_patch"]).items() if path in existing
        }
        reasons.append(None if edited else "no existing file edited")
        if edited:
            identifier = row["instance_id"].partition("__")[2]
            cases.append(Case(identifier, identifier, row["problem_statement"], parent, None, edited))
    return Dataset(
        name=name,
        title=title,
        repository=git.root,
        origin="public",
        ticket_source="GitHub issues, collected by SWE-bench",
        split="all",
        cases=tuple(cases),
        excluded=count_reasons(reasons),
    )


def lines_in_patch(patch: str) -> dict[str, int]:
    """Number of added and removed lines by path, for the files that a git patch edits in place."""
    changed: dict[str, int] = {}
    for part in re.split(r"^diff --git ", patch, flags=re.MULTILINE)[1:]:
        old = re.search(r"^--- a/(.+?)\t?$", part, re.MULTILINE)
        new = re.search(r"^\+\+\+ b/(.+?)\t?$", part, re.MULTILINE)
        if old and new and old[1] == new[1]:
            body = part[new.end() :].splitlines()
            changed[new[1]] = sum(line.startswith(("+", "-")) for line in body)
    return changed


def _compare_with_manifest(file: Path, dataset: Dataset, source: dict[str, str]) -> None:
    manifest = {
        "repository": source["git"],
        "commit": source["commit"],
        "tickets": dataset.ticket_source,
        "sha256": dataset.sha256,
        "excluded": dataset.excluded,
        "cases": [_entry(case) for case in dataset.cases],
    }
    if not file.exists():
        file.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    elif json.loads(file.read_text(encoding="utf-8")) != manifest:
        raise Invalid(
            f"The cases of {dataset.title} are not the ones in {file.name}, so the results could not be compared. "
            "Fetch the data again, or delete that file if the rules were changed on purpose."
        )


# ---------------------------------------------------------------------------------------------------------------------
# A commit history
# ---------------------------------------------------------------------------------------------------------------------


async def own(path: Path) -> Dataset:
    """Any other repository on this computer. Its results never leave ``.local``."""
    git = await GitRepository.open(str(path))
    return await _from_history(git, await git.resolve("HEAD"), name=git.name, title=git.name, origin="own")


async def _from_history(git: GitRepository, commit: str, *, name: str, title: str, origin: Origin) -> Dataset:
    cases: list[Case] = []
    reasons: list[str | None] = []
    for candidate in await git.history(commit, _LOOK_BACK):
        changes = await git.changes(candidate.parents[0], candidate.sha) if len(candidate.parents) == 1 else []
        reasons.append(why_not(candidate, changes))
        if reasons[-1] is None:
            lines = await git.changed_lines(candidate.parents[0], candidate.sha)
            edited = {file: lines.get(file, 0) for file in edited_files(changes)}
            cases.append(_case(candidate, edited, show_text=origin == "own"))
        if len(cases) == FROM_HISTORY:
            break
    if not cases:
        raise NotFound(f"None of the last commits of {title} can be used as a test case: {count_reasons(reasons)}")
    return Dataset(
        name=name,
        title=title,
        repository=git.root,
        origin=origin,
        ticket_source="commit messages, written after the change",
        split="all",
        cases=tuple(cases),
        excluded=count_reasons(reasons),
    )


def _case(commit: Commit, edited: dict[str, int], *, show_text: bool) -> Case:
    short = commit.sha[:10]
    return Case(short, commit.subject if show_text else short, ticket_of(commit), commit.parents[0], commit.sha, edited)


def same_snapshot(datasets: Sequence[Dataset]) -> dict[tuple[Path, str], list[tuple[Dataset, Case]]]:
    """Cases grouped by the commit that has to be indexed for them, so that no commit is indexed twice."""
    groups: dict[tuple[Path, str], list[tuple[Dataset, Case]]] = {}
    for dataset in datasets:
        for case in dataset.cases:
            groups.setdefault((dataset.repository, case.parent), []).append((dataset, case))
    return groups
