"""What the agent asks the code graph after the search: which names exist, who uses the edited code, and which tests
reach it.

"Edited" means the evidence that the model labelled ``edit``. A symbol stands for its members too: whoever calls a
method uses the class.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, cast

from blast_radius.agent.names import Name
from blast_radius.errors import Conflict
from blast_radius.graph import queries as q
from blast_radius.graph.store import GraphReader, Row
from blast_radius.ingest.filenames import left_out
from blast_radius.ingest.ir import MODULE
from blast_radius.models.domain import EdgeKind, Evidence, EvidenceId, TestLink
from blast_radius.retrieval.service import graph_path

MAX_TESTS = 20
_TEST_HOPS = 3
_EVEN = 1.0
"""No discount for distance: tests are sorted by it anyway."""


@dataclass(frozen=True, slots=True)
class Origin:
    commit: str
    embedding_model: str
    embedding_digest: str


async def origin_of(graph: GraphReader, snapshot: str) -> Origin:
    """Ask this before anything else. A snapshot that was deleted looks like code in which no name exists and which
    nobody uses, and a brief would say so."""
    rows = await graph.read(q.SNAPSHOT, repo=snapshot)
    if not rows:
        raise Conflict(f"{snapshot} is not indexed any more. Index it again first.")
    return Origin(**rows[0])


@dataclass(frozen=True, slots=True)
class KnownNames:
    defined: frozenset[str] = frozenset()
    """Symbols and files, spelled as in the question."""
    packages: frozenset[str] = frozenset()
    written: frozenset[str] = frozenset()
    """Words that occur somewhere in the text of the snapshot, in lower case."""

    def has(self, name: Name) -> bool:
        if name.is_path or not name.is_certain:
            # For a word that may be plain English, it is not enough that somebody has written it before.
            return self.defined.issuperset(name.parts)
        return all(map(self.has_part, name.parts))

    def has_part(self, part: str) -> bool:
        return part in self.defined or as_written(part) in self.written

    def cannot_tell(self, name: Name) -> bool:
        """Members of a package, and files that are never indexed, such as a lock file."""
        if name.is_path:
            return left_out(name.text) is not None
        return name.owner is not None and not self.packages.isdisjoint({name.owner, name.owner.lower()})


@dataclass(frozen=True, slots=True)
class Use:
    """A place in another file that uses a piece of edited code."""

    file: str
    symbol: str | None
    lines: tuple[int, ...]
    via: EdgeKind
    uses: EvidenceId


async def known_names(graph: GraphReader, snapshot: str, names: Iterable[Name]) -> KnownNames:
    names = list(names)
    parts = {part for name in names for part in name.parts}
    owners = {spelling for name in names if name.owner for spelling in (name.owner, name.owner.lower())}
    if not parts:
        return KnownNames()
    rows = await graph.read(q.KNOWN_NAMES, repo=snapshot, names=sorted(parts | owners))
    defined = frozenset(row["name"] for row in rows if row["found"] != "package")
    packages = frozenset(row["name"] for row in rows if row["found"] == "package")
    # Columns, settings and message keys are not symbols, but they are written down somewhere.
    words = {as_written(part) for name in names if name.is_certain and not name.is_path for part in name.parts}
    others = words - {as_written(name) for name in defined}
    written = await graph.read(q.WRITTEN_NAMES, repo=snapshot, names=sorted(others)) if others else []
    return KnownNames(defined, packages, frozenset(row["name"] for row in written))


def as_written(name: str) -> str:
    """The form in which the index stores a whole identifier."""
    return name.lower().strip("_")


async def direct_uses(graph: GraphReader, snapshot: str, edited: Sequence[Evidence]) -> list[Use]:
    """Uses in files that are not tests, one step away. Files in order, and calls before mere imports."""
    seeds = await _seeds(graph, snapshot, edited)
    rows = await graph.read(q.DIRECT_USES, repo=snapshot, seeds=seeds) if seeds else []
    return [
        Use(
            file=row["file"],
            symbol=None if row["symbol"] == MODULE else row["symbol"],
            lines=tuple(row["lines"]),
            via=cast(Any, row["via"]),
            uses=row["uses"],
        )
        for row in rows
    ]


async def reaching_tests(graph: GraphReader, snapshot: str, edited: Sequence[Evidence]) -> list[TestLink]:
    """The tests that are closest to the edited code, by calls over a few steps or by a direct import."""
    seeds = await _seeds(graph, snapshot, edited)
    if not seeds:
        return []
    tests = {row["path"] for row in await graph.read(q.FILES, repo=snapshot) if row["is_test"]}
    symbols = [seed for seed in seeds if seed["symbol"]]
    rows = [
        *await graph.read(q.expand_symbols("dependent", _TEST_HOPS), seeds=symbols, decay=_EVEN),
        *await graph.read(q.expand_files("dependent", 1), seeds=seeds, decay=_EVEN),
    ]
    # Of two equally short ways, a chain of calls says more than an import.
    rows.sort(key=lambda row: (row["hops"], not row["symbols"], -row["weight"], row["file"], row["entry"]))
    closest: dict[str, Row] = {}
    for row in rows:
        if row["file"] in tests:
            closest.setdefault(row["file"], row)
    return [
        TestLink(file=file, symbols=row["symbols"], hops=row["hops"], path=graph_path(row, "dependent"))
        for file, row in list(closest.items())[:MAX_TESTS]
    ]


async def _seeds(graph: GraphReader, snapshot: str, edited: Sequence[Evidence]) -> list[Row]:
    """Where a walk starts. An overloaded function has several nodes, so one item can give several seeds."""
    if not edited:
        return []
    ids: dict[tuple[str, str], list[str]] = {}
    for row in await graph.read(q.SYMBOLS_OF_FILES, repo=snapshot, files=sorted({item.file for item in edited})):
        ids.setdefault((row["file"], row["qualname"]), []).append(row["id"])
    seeds: list[Row] = []
    for item in edited:
        start = {"uses": item.id, "file": item.file, "file_id": f"{snapshot}::{item.file}"}
        if item.symbol is None:
            seeds.append({**start, "symbol": None, "names": []})
        else:
            # To call a method, another file imports its class.
            names = [item.symbol.partition(".")[0]]
            seeds += [{**start, "symbol": id, "names": names} for id in ids[item.file, item.symbol]]
    return seeds
