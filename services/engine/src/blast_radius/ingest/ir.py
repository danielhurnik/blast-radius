"""What the parser knows about one snapshot, before anything is written to Neo4j.

Plain dataclasses, because parsing runs in worker processes and these have to be pickled. Paths are repository-relative
with forward slashes. A symbol id is ``<path>::<qualname>``, with ``#<line>`` added when a file defines the same
qualified name twice (overloads, property getter and setter).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from blast_radius.models.domain import SymbolKind

MODULE = "<module>"
"""Qualified name of the symbol that owns a file's top-level code."""


def symbol_id(path: str, qualname: str) -> str:
    return f"{path}::{qualname}"


@dataclass(slots=True)
class FileIR:
    path: str
    language: str
    blob: str
    loc: int
    is_test: bool
    has_error: bool = False
    """The parser recovered from a syntax error, so this file's symbols and calls may be incomplete."""


@dataclass(slots=True)
class SymbolIR:
    id: str
    file: str
    name: str
    qualname: str
    kind: SymbolKind
    start_line: int
    end_line: int
    signature: str = ""
    doc: str = ""
    exported: bool = False
    parent: str | None = None
    """Id of the class or function this symbol is defined in; null at the top level."""


@dataclass(slots=True)
class SymbolEdge:
    """``source`` uses ``target``. ``lines`` are positions in the source's file."""

    source: str
    target: str
    kind: str
    lines: list[int]


@dataclass(slots=True)
class FileEdge:
    """``source`` imports ``target``. An empty ``names`` means the whole module (``import x``, ``import * as x``)."""

    source: str
    target: str
    names: list[str]
    line: int


@dataclass(slots=True)
class PackageUse:
    file: str
    package: str


@dataclass(slots=True)
class ChunkIR:
    id: str
    file: str
    symbol: str | None
    """Id of the symbol the chunk belongs to; null for files without symbols."""
    start_line: int
    end_line: int
    text: str
    """Source lines exactly as they are in the file (after secrets were masked)."""
    search_text: str
    """What BM25 sees: path, qualified name and body, with identifiers also split into words."""
    embed_text: str
    """What the embedding model sees: a one-line header and the body, without the task prefix."""


@dataclass(slots=True)
class SnapshotIR:
    id: str
    name: str
    commit: str
    ref: str
    files: list[FileIR] = field(default_factory=list)
    symbols: list[SymbolIR] = field(default_factory=list)
    symbol_edges: list[SymbolEdge] = field(default_factory=list)
    file_edges: list[FileEdge] = field(default_factory=list)
    packages: list[PackageUse] = field(default_factory=list)
    chunks: list[ChunkIR] = field(default_factory=list)
    sites_total: int = 0
    sites_resolved: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    """Files left out, by reason."""
    redacted: int = 0
    """Secret-looking values that were masked before anything was stored."""
