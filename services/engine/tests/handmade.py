"""A repository small enough to check every query by hand.

repo.py     class Repo { save, load }      helper()
service.py  create() calls Repo.save       report() calls helper()
api.py      post() calls service.create
cli.py      main() calls api.post           class Main extends service.Base
other.py    imports helper from repo.py, uses nothing else
whole.py    does `import repo` (whole module)
test_service.py  test_create() calls service.create
"""

from __future__ import annotations

from collections.abc import Sequence

from blast_radius.graph.load import finish_snapshot, write_snapshot
from blast_radius.graph.store import GraphWriter
from blast_radius.ingest.ir import (
    ChunkIR,
    FileEdge,
    FileIR,
    PackageUse,
    SnapshotIR,
    SymbolEdge,
    SymbolIR,
    symbol_id,
)
from blast_radius.models.domain import SymbolKind
from blast_radius.retrieval.text import searchable
from blast_radius.storage.embeddings import Vector

REPO = "handmade@000000000001"


def _symbol(file: str, qualname: str, kind: SymbolKind, line: int, parent: str | None = None) -> SymbolIR:
    return SymbolIR(
        id=symbol_id(file, qualname),
        file=file,
        name=qualname.rpartition(".")[2],
        qualname=qualname,
        kind=kind,
        start_line=line,
        end_line=line + 3,
        parent=symbol_id(file, parent) if parent else None,
    )


SYMBOLS = [
    _symbol("repo.py", "Repo", "class", 1),
    _symbol("repo.py", "Repo.save", "method", 2, "Repo"),
    _symbol("repo.py", "Repo.load", "method", 6, "Repo"),
    _symbol("repo.py", "helper", "function", 12),
    _symbol("service.py", "create", "function", 3),
    _symbol("service.py", "report", "function", 9),
    _symbol("service.py", "Base", "class", 14),
    _symbol("api.py", "post", "function", 4),
    _symbol("cli.py", "main", "function", 5),
    _symbol("cli.py", "Main", "class", 10),
    _symbol("test_service.py", "test_create", "function", 2),
]
FILES = ["api.py", "cli.py", "other.py", "repo.py", "service.py", "test_service.py", "whole.py"]


def call(source: str, target: str, line: int) -> SymbolEdge:
    return SymbolEdge(source=source, target=target, kind="CALLS", lines=[line])


CALLS = [
    call("service.py::create", "repo.py::Repo.save", 5),
    call("service.py::report", "repo.py::helper", 11),
    call("api.py::post", "service.py::create", 6),
    call("cli.py::main", "api.py::post", 8),
    call("test_service.py::test_create", "service.py::create", 3),
    SymbolEdge(source="cli.py::Main", target="service.py::Base", kind="REFERENCES", lines=[10]),
]
IMPORTS = [
    FileEdge("service.py", "repo.py", ["Repo", "helper"], 1),
    FileEdge("api.py", "service.py", ["create"], 1),
    FileEdge("cli.py", "api.py", ["post"], 1),
    FileEdge("other.py", "repo.py", ["helper"], 2),
    FileEdge("whole.py", "repo.py", [], 3),
    FileEdge("test_service.py", "service.py", ["create"], 1),
]


def handmade(repo: str = REPO) -> SnapshotIR:
    texts = {
        "repo.py": "class Repo: def save(self, invoice): store the invoice total",
        "service.py": "def create(repo): repo.save(rounded total)",
        "api.py": "def post(): create()",
        "cli.py": "def main(): post()",
        "other.py": "from repo import helper",
        "whole.py": "import repo",
        "test_service.py": "def test_create(): create()",
    }
    first_symbol = {symbol.file: symbol.id for symbol in reversed(SYMBOLS)}
    return SnapshotIR(
        id=repo,
        name="handmade",
        commit="0" * 40,
        ref="main",
        files=[FileIR(path, "python", "b" * 40, 20, path.startswith("test_")) for path in FILES],
        symbols=list(SYMBOLS),
        symbol_edges=list(CALLS),
        file_edges=list(IMPORTS),
        packages=[PackageUse("api.py", "fastapi"), PackageUse("cli.py", "fastapi")],
        chunks=[
            ChunkIR(f"{path}#0", path, first_symbol.get(path), 1, 20, texts[path], searchable(path, texts[path]), "")
            for path in FILES
        ],
    )


async def load_snapshot(
    writer: GraphWriter, ir: SnapshotIR, vectors: Sequence[Vector], *, embedding_model: str, embedding_digest: str
) -> dict[str, int]:
    """What the last two steps of the pipeline do."""
    await write_snapshot(writer, ir, vectors, embedding_model=embedding_model, embedding_digest=embedding_digest)
    return await finish_snapshot(writer, ir)
