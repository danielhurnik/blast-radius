"""Writes one snapshot into Neo4j, checks what arrived, and removes snapshots again."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from math import sqrt
from typing import Any

from blast_radius.errors import IngestFailed
from blast_radius.graph import queries as q
from blast_radius.graph.store import GraphWriter, Query, Row
from blast_radius.ingest.ir import SnapshotIR
from blast_radius.storage.embeddings import Vector

_SMALL = 5000
_WITH_VECTORS = 250


def edge_weights(pairs: Iterable[tuple[str, str]]) -> dict[tuple[str, str], float]:
    """``1 / sqrt(dependents of the target * dependencies of the source)`` for each distinct (source, target)."""
    distinct = set(pairs)
    dependents: dict[str, int] = defaultdict(int)
    dependencies: dict[str, int] = defaultdict(int)
    for source, target in distinct:
        dependencies[source] += 1
        dependents[target] += 1
    return {pair: 1 / sqrt(dependents[pair[1]] * dependencies[pair[0]]) for pair in distinct}


async def ensure_schema(writer: GraphWriter) -> None:
    for statement in q.BASE_SCHEMA:
        await writer.autocommit(statement)
    await writer.autocommit(q.AWAIT_INDEXES)


async def delete_snapshot(writer: GraphWriter, repo: str) -> None:
    # Indexes first: deleting thousands of indexed nodes one by one is much slower.
    for statement in q.drop_snapshot_indexes(repo):
        await writer.autocommit(statement)
    await writer.autocommit(q.DELETE_SNAPSHOT, repo=repo)
    await writer.write(q.DELETE_SNAPSHOT_NODE, repo=repo)


async def write_snapshot(
    writer: GraphWriter,
    ir: SnapshotIR,
    vectors: Sequence[Vector],
    *,
    embedding_model: str,
    embedding_digest: str,
) -> dict[str, int]:
    """Replace the snapshot and return how much was sent. No reader sees it before ``finish_snapshot``.

    So a run that was killed half way leaves nothing that could be mistaken for a complete index.
    """
    if len(vectors) != len(ir.chunks):
        raise ValueError(f"{len(ir.chunks)} chunks but {len(vectors)} vectors")
    dimensions = len(vectors[0]) if vectors else 0
    if not dimensions or any(len(vector) != dimensions for vector in vectors):
        raise IngestFailed("The embedding model returned vectors of different lengths, or none at all.")

    repo = ir.id
    await delete_snapshot(writer, repo)
    await writer.write(
        q.LOAD_SNAPSHOT,
        repo=repo,
        name=ir.name,
        commit=ir.commit,
        ref=ir.ref,
        embedding_model=embedding_model,
        embedding_digest=embedding_digest,
    )

    def gid(local: str) -> str:
        return f"{repo}::{local}"

    symbol_pairs = edge_weights((edge.source, edge.target) for edge in ir.symbol_edges)
    file_pairs = edge_weights((edge.source, edge.target) for edge in ir.file_edges)

    def symbol_edges(kind: str) -> list[Row]:
        return [
            {
                "source": gid(edge.source),
                "target": gid(edge.target),
                "lines": edge.lines,
                "weight": symbol_pairs[edge.source, edge.target],
            }
            for edge in ir.symbol_edges
            if edge.kind == kind
        ]

    async def load(query: Query, rows: list[Row], what: str) -> None:
        check(await writer.write_rows(query, rows, batch=_SMALL, repo=repo), len(rows), what)

    def check(written: int, sent: int, what: str) -> None:
        if written != sent:
            raise IngestFailed(f"Only {written} of {sent} {what} could be stored in Neo4j.")

    await load(
        q.LOAD_FILES,
        [
            {
                "id": gid(file.path),
                "path": file.path,
                "language": file.language,
                "blob": file.blob,
                "loc": file.loc,
                "is_test": file.is_test,
                "has_error": file.has_error,
            }
            for file in ir.files
        ],
        "files",
    )
    await load(
        q.LOAD_SYMBOLS,
        [
            {
                "id": gid(symbol.id),
                "file_id": gid(symbol.file),
                "file": symbol.file,
                "name": symbol.name,
                "qualname": symbol.qualname,
                "kind": symbol.kind,
                "start_line": symbol.start_line,
                "end_line": symbol.end_line,
                "signature": symbol.signature,
                "doc": symbol.doc,
                "exported": symbol.exported,
            }
            for symbol in ir.symbols
        ],
        "symbols",
    )
    await load(
        q.LOAD_MEMBERS,
        [{"parent": gid(symbol.parent), "child": gid(symbol.id)} for symbol in ir.symbols if symbol.parent],
        "members",
    )
    await load(q.LOAD_CALLS, symbol_edges("CALLS"), "calls")
    await load(q.LOAD_REFERENCES, symbol_edges("REFERENCES"), "references")
    await load(
        q.LOAD_IMPORTS,
        [
            {
                "source": gid(edge.source),
                "target": gid(edge.target),
                "names": edge.names,
                "line": edge.line,
                "weight": file_pairs[edge.source, edge.target],
            }
            for edge in ir.file_edges
        ],
        "imports",
    )
    await load(
        q.LOAD_PACKAGES,
        [{"file_id": gid(use.file), "id": gid(f"package:{use.package}"), "name": use.package} for use in ir.packages],
        "packages",
    )
    # A generator: as Python lists, the vectors of a large repository would need hundreds of megabytes at once.
    chunk_rows: Iterable[dict[str, Any]] = (
        {
            "id": gid(chunk.id),
            "file_id": gid(chunk.file),
            "file": chunk.file,
            "symbol_id": gid(chunk.symbol) if chunk.symbol else None,
            "start_line": chunk.start_line,
            "end_line": chunk.end_line,
            "text": chunk.text,
            "search_text": chunk.search_text,
            "embedding": vector.tolist(),
        }
        for chunk, vector in zip(ir.chunks, vectors, strict=True)
    )
    check(
        await writer.write_rows(q.load_chunks(repo), chunk_rows, batch=_WITH_VECTORS, repo=repo),
        len(ir.chunks),
        "chunks",
    )
    await writer.autocommit(q.create_text_index(repo))
    await writer.autocommit(q.create_vector_index(repo, dimensions))
    await writer.autocommit(q.AWAIT_INDEXES)

    return {"symbols": len(ir.symbols), "relationships": len(ir.symbol_edges) + len(ir.file_edges)}


async def finish_snapshot(writer: GraphWriter, ir: SnapshotIR) -> dict[str, int]:
    """Compare what Neo4j holds with what was parsed, then let readers see it. Returns the counts by kind."""
    stored: dict[str, int] = {row["kind"]: row["n"] for row in await writer.read(q.COUNTS, repo=ir.id)}
    expected = {
        "files": len(ir.files),
        "symbols": len(ir.symbols),
        "chunks": len(ir.chunks),
        "CALLS": sum(edge.kind == "CALLS" for edge in ir.symbol_edges),
        "REFERENCES": sum(edge.kind == "REFERENCES" for edge in ir.symbol_edges),
        "IMPORTS": len(ir.file_edges),
        "HAS_MEMBER": sum(symbol.parent is not None for symbol in ir.symbols),
    }
    wrong = {kind: (stored.get(kind, 0), n) for kind, n in expected.items() if stored.get(kind, 0) != n}
    if wrong:
        detail = ", ".join(f"{kind}: {got} stored, {want} parsed" for kind, (got, want) in sorted(wrong.items()))
        raise IngestFailed(f"The graph does not match the parsed code ({detail}).")
    await writer.write(q.MARK_READY, repo=ir.id)
    return expected
