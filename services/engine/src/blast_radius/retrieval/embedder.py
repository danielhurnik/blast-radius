"""Turns text into vectors through the local embedding model, with a cache for code.

nomic-embed-text was trained with a task prefix on every text. Ollama does not add it, and leaving it out quietly makes
the vector ranking worse, so it is part of the text and part of the cache key here.
"""

from __future__ import annotations

from array import array
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from itertools import batched
from typing import Protocol, Self

from blast_radius.ollama import ContextOverflow, OllamaClient
from blast_radius.storage.embeddings import EmbeddingCache, Vector, cache_key
from blast_radius.tracing import span

DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "
_BATCH = 32
_SHORTEST = 200

Progress = Callable[[int, int], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class EmbedResult:
    vectors: list[Vector]
    cached: int
    embedded: int
    shortened: int
    """Texts that did not fit the model's window and were embedded without their tail."""


class Embedder(Protocol):
    @property
    def model(self) -> str: ...
    @property
    def digest(self) -> str: ...
    async def documents(self, texts: Sequence[str], progress: Progress | None = None) -> EmbedResult: ...
    async def query(self, text: str) -> list[float]: ...


class OllamaEmbedder:
    def __init__(self, client: OllamaClient, cache: EmbeddingCache, *, model: str, digest: str) -> None:
        self._client = client
        self._cache = cache
        self._model = model
        self._digest = digest
        self._shortened = 0

    @classmethod
    async def open(cls, client: OllamaClient, cache: EmbeddingCache, model: str) -> Self:
        """Fails with a sentence to act on when the model is not installed."""
        info = await client.model(model)
        return cls(client, cache, model=model, digest=info.digest)

    @property
    def model(self) -> str:
        return self._model

    @property
    def digest(self) -> str:
        return self._digest

    async def documents(self, texts: Sequence[str], progress: Progress | None = None) -> EmbedResult:
        keys = [cache_key(self._digest, DOCUMENT_PREFIX, text) for text in texts]
        found = await self._cache.get_many(list(dict.fromkeys(keys)))
        missing = {key: text for key, text in zip(keys, texts, strict=True) if key not in found}
        cached = len(found)
        self._shortened = 0
        done = 0
        for batch in batched(missing.items(), _BATCH):
            vectors = await self._embed([DOCUMENT_PREFIX + text for _, text in batch])
            fresh = {key: vector for (key, _), vector in zip(batch, vectors, strict=True)}
            await self._cache.put_many(fresh)
            found.update(fresh)
            done += len(batch)
            if progress is not None:
                await progress(done, len(missing))
        return EmbedResult([found[key] for key in keys], cached, len(missing), self._shortened)

    async def query(self, text: str) -> list[float]:
        """Not cached: whoever deletes a run expects that nothing of its ticket is left, and a vector says a lot."""
        described = {
            "gen_ai.operation.name": "embeddings",
            "gen_ai.provider.name": "ollama",
            "gen_ai.request.model": self._model,
        }
        with span(f"embeddings {self._model}", "embedding", **described):
            return (await self._embed([QUERY_PREFIX + text]))[0].tolist()

    async def _embed(self, texts: list[str]) -> list[Vector]:
        try:
            return [array("f", vector) for vector in await self._client.embed(self._model, texts)]
        except ContextOverflow:
            if len(texts) > 1:
                return [vector for text in texts for vector in await self._embed([text])]
            # Dense text such as a file of translations can need far more tokens per character than code. Keep the
            # beginning, and count it, so the ingest report can say that it happened.
            text = texts[0]
            if len(text) <= _SHORTEST:
                raise
            self._shortened += 1
            return await self._embed_shorter(text)

    async def _embed_shorter(self, text: str) -> list[Vector]:
        while True:
            text = text[: len(text) * 2 // 3]
            try:
                return [array("f", vector) for vector in await self._client.embed(self._model, [text])]
            except ContextOverflow:
                if len(text) <= _SHORTEST:
                    raise
