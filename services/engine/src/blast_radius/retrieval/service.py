"""The retriever: ticket in, ranked files and numbered evidence out.

Two text channels find where a ticket enters the code: BM25 and vector similarity. The code graph then follows calls,
references and imports from there, and re-scores the list. The evals call the same methods, one channel at a time.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from blast_radius.errors import Invalid
from blast_radius.graph import queries as q
from blast_radius.graph.store import GraphReader, Row, recording
from blast_radius.ingest.ir import MODULE
from blast_radius.models.domain import Channel, PathStep, RankedFile, Relation, RetrievalResult
from blast_radius.retrieval.config import RetrievalConfig
from blast_radius.retrieval.embedder import Embedder
from blast_radius.retrieval.evidence import FileFacts, build_evidence, choose_files, term_hits
from blast_radius.retrieval.fuse import blend, graph_mass, reciprocal_rank_fusion, seed_weights
from blast_radius.retrieval.text import Term, lucene_query, ticket_terms

GraphRelation = Literal["dependent", "dependency"]
GRAPH_RELATIONS: tuple[GraphRelation, ...] = ("dependent", "dependency")


@dataclass(frozen=True, slots=True)
class ChunkHit:
    start_line: int
    end_line: int
    symbol: str | None
    """Graph id of the symbol the chunk belongs to."""


@dataclass(frozen=True, slots=True)
class FileHit:
    """A file found by text search, with its best chunks."""

    file: str
    score: float
    chunks: tuple[ChunkHit, ...]


@dataclass(frozen=True, slots=True)
class Reach:
    """How the graph walk got to a file: the shortest chain from any entry file."""

    entry: str
    relation: GraphRelation
    hops: int
    symbols: tuple[str, ...]
    path: tuple[PathStep, ...]


@dataclass(slots=True)
class Ranking:
    order: list[tuple[str, float, float]]
    """``(file, share from text, share from graph)``, best first."""
    entries: list[str] = field(default_factory=list)
    """Files the graph walk started from."""
    reach: dict[str, Reach] = field(default_factory=dict)

    @property
    def files(self) -> list[str]:
        return [file for file, _, _ in self.order]


class Retriever:
    def __init__(self, graph: GraphReader, embedder: Embedder, config: RetrievalConfig) -> None:
        self._graph = graph
        self._embedder = embedder
        self.config = config

    # -- the text channels --------------------------------------------------------------------------------------------

    async def lexical(self, repo: str, terms: list[Term]) -> list[FileHit]:
        words = lucene_query(terms, self.config.text.max_terms)
        if words is None:
            return []
        return _file_hits(await self._graph.read(q.lexical_search(repo), repo=repo, terms=words, **self._limits()))

    async def vector(self, repo: str, ticket: str, *, chunks: int) -> list[FileHit]:
        """``chunks`` is the size of the snapshot; it decides between comparing everything and using the index."""
        vector = await self._embedder.query(ticket[: self.config.text.max_query_chars])
        limits = self._limits()
        if chunks <= self.config.search.exact_below_chunks:
            rows = await self._graph.read(q.VECTOR_SEARCH_EXACT, repo=repo, vector=vector, **limits)
        else:
            nearest = limits["files"] * limits["per_file"] * 4
            rows = await self._graph.read(
                q.vector_search_index(repo), repo=repo, vector=vector, nearest=nearest, **limits
            )
        return _file_hits(rows)

    def _limits(self) -> dict[str, int]:
        return {"files": self.config.search.files, "per_file": self.config.search.chunks_per_file}

    # -- the graph ----------------------------------------------------------------------------------------------------

    async def rank(self, repo: str, channels: Sequence[list[FileHit]], *, graph: bool) -> Ranking:
        """Fuse the text channels, then let the graph re-score the result."""
        cfg = self.config
        text_order = reciprocal_rank_fusion([[hit.file for hit in hits] for hits in channels], cfg.fusion.rrf_k)
        weights = seed_weights(text_order[: cfg.search.files])
        if not graph:
            return Ranking(order=blend(weights, {}, 0.0))
        entries = list(weights)[: cfg.graph.seed_files]
        strengths, reach = await self._expand(repo, entries, channels, weights)
        mass = graph_mass(weights, strengths)
        return Ranking(order=blend(weights, mass, cfg.graph.beta), entries=entries, reach=reach)

    async def _expand(
        self, repo: str, entries: list[str], channels: Sequence[list[FileHit]], weights: dict[str, float]
    ) -> tuple[dict[str, dict[str, float]], dict[str, Reach]]:
        matched = _matched_symbols(entries, channels)
        symbol_seeds = [{"file": file, "symbol": symbol} for file in entries for symbol in matched[file]]
        file_seeds = [
            {"file": file, "file_id": f"{repo}::{file}", "names": _top_level_names(matched[file])} for file in entries
        ]
        strengths: dict[str, dict[str, float]] = {}
        best: dict[str, tuple[tuple[Any, ...], Reach]] = {}
        for relation in GRAPH_RELATIONS:
            for seeds, query in (
                (symbol_seeds, q.expand_symbols(relation, self.config.graph.hops)),
                (file_seeds, q.expand_files(relation, self.config.graph.hops)),
            ):
                if not seeds:
                    continue
                for row in await self._graph.read(query, seeds=seeds, decay=self.config.graph.decay):
                    entry, file, strength = row["entry"], row["file"], row["weight"]
                    reached = strengths.setdefault(entry, {})
                    # One edge often shows up in both walks (a call and the import that makes it possible).
                    reached[file] = max(reached.get(file, 0.0), strength)
                    # Shortest first; then the stronger one; symbol paths say more than file paths; then a fixed order.
                    order = (
                        row["hops"],
                        -weights[entry] * strength,
                        not row["symbols"],
                        relation != "dependent",
                        entry,
                    )
                    if file not in best or order < best[file][0]:
                        best[file] = (order, _reach(row, relation))
        return strengths, {file: reach for file, (_, reach) in best.items()}

    # -- the whole thing ----------------------------------------------------------------------------------------------

    async def retrieve(self, snapshot: str, ticket: str, channels: Sequence[Channel]) -> RetrievalResult:
        if "lexical" not in channels and "vector" not in channels:
            raise Invalid("The graph needs a starting point: switch on text search or vector search.")
        started = time.perf_counter()
        cfg = self.config.evidence
        with recording() as queries:
            files = {
                row["path"]: FileFacts(language=row["language"], is_test=row["is_test"])
                for row in await self._graph.read(q.FILES, repo=snapshot)
            }
            chunks = await self._graph.read(q.CHUNK_COUNT, repo=snapshot)
            terms = ticket_terms(ticket)
            found: dict[Channel, list[FileHit]] = {}
            if "lexical" in channels:
                found["lexical"] = await self.lexical(snapshot, terms)
            if "vector" in channels:
                found["vector"] = await self.vector(snapshot, ticket, chunks=chunks[0]["n"])
            ranking = await self.rank(snapshot, list(found.values()), graph="graph" in channels)

            hits = {channel: {hit.file: hit for hit in channel_hits} for channel, channel_hits in found.items()}
            ranked = [
                _ranked_file(position, item, ranking, hits, files[item[0]])
                for position, item in enumerate(ranking.order, start=1)
            ]
            shown = choose_files(ranked, cfg)
            candidates = list(dict.fromkeys([file.file for file in ranked[: cfg.ranked_files]] + shown))
            sources = await self._graph.read(q.CHUNKS_OF_FILES, repo=snapshot, files=candidates)
            symbols = await self._graph.read(q.SYMBOLS_OF_FILES, repo=snapshot, files=shown)
            by_file = {file.file: file for file in ranked}
            evidence = build_evidence(
                [by_file[file] for file in shown],
                spans={file: _best_span(file, hits) for file in shown},
                sources=sources,
                symbols=symbols,
                terms=terms,
                max_chars=cfg.max_chars,
            )
        return RetrievalResult(
            snapshot=snapshot,
            channels=list(channels),
            config_hash=self.config.hash,
            corpus_files=len(files),
            ranked=[by_file[file] for file in candidates],
            evidence=evidence,
            tests=[file for file in ranked if file.is_test][: cfg.tests],
            terms=term_hits(terms, sources),
            queries=queries,
            ms=(time.perf_counter() - started) * 1000,
        )


def _file_hits(rows: list[Row]) -> list[FileHit]:
    """Rows come sorted by file score and then by chunk position."""
    chunks: dict[str, list[ChunkHit]] = {}
    scores: dict[str, float] = {}
    for row in rows:
        scores.setdefault(row["file"], row["score"])
        chunks.setdefault(row["file"], []).append(ChunkHit(row["start_line"], row["end_line"], row["symbol"]))
    return [FileHit(file, scores[file], tuple(chunks[file])) for file in scores]


def _matched_symbols(entries: list[str], channels: Sequence[list[FileHit]]) -> dict[str, list[str]]:
    matched: dict[str, list[str]] = {file: [] for file in entries}
    for hits in channels:
        for hit in hits:
            if hit.file in matched:
                matched[hit.file].extend(chunk.symbol for chunk in hit.chunks if chunk.symbol)
    return {file: list(dict.fromkeys(symbols)) for file, symbols in matched.items()}


def _qualname(symbol: str) -> str:
    return symbol.rpartition("::")[2].partition("#")[0]


def _top_level_names(symbols: list[str]) -> list[str]:
    """Names another file would import to use these symbols: a method is reached through its class."""
    names = {_qualname(symbol).partition(".")[0] for symbol in symbols}
    return sorted(names - {MODULE}) if MODULE not in names else []


def _reach(row: Row, relation: GraphRelation) -> Reach:
    return Reach(row["entry"], relation, row["hops"], tuple(row["symbols"]), tuple(graph_path(row, relation)))


def graph_path(row: Row, relation: GraphRelation) -> list[PathStep]:
    """The chain in a row of ``expand_symbols`` or ``expand_files``, starting at the entry."""
    steps, links = row["steps"], row["links"]
    path = [_step(steps[0], steps[0]["start_line"], None)]
    for step, link in zip(steps[1:], links, strict=True):
        # Towards dependents, the use is written in the file we arrive at. Towards dependencies it is in the file we
        # came from, so the interesting line is where the thing is defined.
        line = link["lines"][0] if relation == "dependent" and link["lines"] else step["start_line"]
        path.append(_step(step, line, link["via"]))
    return path


def _step(step: Row, line: int, via: str | None) -> PathStep:
    symbol = step["symbol"]
    return PathStep(file=step["file"], symbol=symbol, kind=step["kind"], line=line, via=cast(Any, via))


def _ranked_file(
    position: int,
    item: tuple[str, float, float],
    ranking: Ranking,
    hits: dict[Channel, dict[str, FileHit]],
    facts: FileFacts,
) -> RankedFile:
    file, text_share, graph_share = item
    reach = ranking.reach.get(file)
    found_by: list[Channel] = [channel for channel in ("lexical", "vector") if file in hits.get(channel, {})]
    if reach is not None:
        found_by.append("graph")
    is_entry = file in ranking.entries or reach is None
    matched = [
        _qualname(chunk.symbol)
        for channel_hits in hits.values()
        if file in channel_hits
        for chunk in channel_hits[file].chunks
        if chunk.symbol
    ]
    relation: Relation = "entry" if is_entry or reach is None else reach.relation
    return RankedFile(
        rank=position,
        file=file,
        language=facts.language,
        is_test=facts.is_test,
        score=text_share + graph_share,
        seed_score=text_share,
        graph_score=graph_share,
        relation=relation,
        hops=0 if is_entry or reach is None else reach.hops,
        found_by=found_by,
        symbols=list(dict.fromkeys([*matched, *(reach.symbols if reach else ())]))[:5],
        path=[] if is_entry or reach is None else list(reach.path),
    )


def _best_span(file: str, hits: dict[Channel, dict[str, FileHit]]) -> ChunkHit | None:
    """The best chunk of the channel that ranks this file higher."""
    found = [
        (list(channel_hits).index(file), channel_hits[file].chunks[0])
        for channel_hits in hits.values()
        if file in channel_hits
    ]
    return min(found, key=lambda pair: pair[0])[1] if found else None
