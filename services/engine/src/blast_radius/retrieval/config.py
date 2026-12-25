"""The retriever's parameters, read from ``defaults.toml`` next to this file."""

from __future__ import annotations

import tomllib
from functools import lru_cache
from importlib import resources
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from blast_radius.canonical import sha256_of


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TextConfig(_Section):
    max_terms: int = Field(ge=1, le=256)
    max_query_chars: int = Field(ge=100)


class SearchConfig(_Section):
    files: int = Field(ge=1)
    chunks_per_file: int = Field(ge=1)
    exact_below_chunks: int = Field(ge=0)


class FusionConfig(_Section):
    rrf_k: int = Field(ge=1)


class GraphConfig(_Section):
    seed_files: int = Field(ge=1)
    hops: int = Field(ge=1, le=4)
    decay: float = Field(gt=0, le=1)
    beta: float = Field(ge=0, le=1)


class EvidenceConfig(_Section):
    max_items: int = Field(ge=1, le=99)
    max_chars: int = Field(ge=100)
    dependents: int = Field(ge=0)
    tests: int = Field(ge=0)
    ranked_files: int = Field(ge=1)


class RetrievalConfig(_Section):
    text: TextConfig
    search: SearchConfig
    fusion: FusionConfig
    graph: GraphConfig
    evidence: EvidenceConfig

    @classmethod
    def parse(cls, toml: str) -> Self:
        return cls.model_validate(tomllib.loads(toml))

    @property
    def hash(self) -> str:
        """Over the values, not the file: editing a comment does not count as changing the retriever."""
        return sha256_of(self)[:12]


@lru_cache(maxsize=1)
def default_config() -> RetrievalConfig:
    return RetrievalConfig.parse(resources.files(__package__).joinpath("defaults.toml").read_text(encoding="utf-8"))
