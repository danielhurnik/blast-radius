"""One byte-exact form for anything we hash: briefs, audit rows, configuration, datasets."""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel


def canonical_json(value: object, *, exclude: set[str] | None = None) -> str:
    """Sorted keys, no spaces, UTF-8 text left as it is. ``exclude`` drops top-level fields of a model."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", exclude=exclude)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_of(value: object, *, exclude: set[str] | None = None) -> str:
    return sha256_text(canonical_json(value, exclude=exclude))
