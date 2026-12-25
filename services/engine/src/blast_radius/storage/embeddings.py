"""Embedding cache, so re-indexing a repository only embeds what changed."""

from __future__ import annotations

import sys
from array import array
from collections.abc import Mapping, Sequence

from blast_radius.canonical import sha256_text
from blast_radius.storage.db import Database

Vector = array[float]
"""float32 values. A Python list of the same numbers takes ten times the memory."""

_BATCH = 500


def cache_key(model_digest: str, prefix: str, text: str) -> str:
    """The digest tells two builds of a model apart, and the prefix is part of what the model has read."""
    return sha256_text(f"{model_digest}\0{prefix}\0{text}")


def _little_endian(values: Vector) -> Vector:
    if sys.byteorder == "big":
        values = array("f", values)
        values.byteswap()
    return values


def pack(vector: Sequence[float]) -> bytes:
    return _little_endian(array("f", vector)).tobytes()


def unpack(blob: bytes) -> Vector:
    return _little_endian(array("f", blob))


class EmbeddingCache:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def get_many(self, keys: Sequence[str]) -> dict[str, Vector]:
        found: dict[str, Vector] = {}
        for start in range(0, len(keys), _BATCH):
            batch = keys[start : start + _BATCH]
            marks = ", ".join("?" for _ in batch)
            rows = await self._db.fetch_all(f"SELECT key, vector FROM embeddings WHERE key IN ({marks})", batch)
            found.update((row["key"], unpack(row["vector"])) for row in rows)
        return found

    async def put_many(self, vectors: Mapping[str, Sequence[float]]) -> None:
        async with self._db.transaction() as tx:
            await tx.executemany(
                "INSERT INTO embeddings (key, vector) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                [(key, pack(vector)) for key, vector in vectors.items()],
            )
