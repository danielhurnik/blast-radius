"""Stand-ins for the local models, for tests and for machines without Ollama.

Nothing here is ever chosen as a fallback. A run that uses it says so in its events, its brief and its audit rows, and
every sentence it writes starts with ``[scripted]``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from array import array
from collections.abc import AsyncGenerator, Iterable, Sequence
from typing import Any

from blast_radius.agent.answers import Reply
from blast_radius.models.domain import EvidenceId, Provider
from blast_radius.ollama import ChatStats, ChatStream
from blast_radius.retrieval.embedder import EmbedResult, Progress
from blast_radius.retrieval.text import STOP_WORDS, index_terms
from blast_radius.storage.embeddings import Vector
from blast_radius.tracing import span

_DIMENSIONS = 256


class HashingEmbedder:
    """Bag of words, hashed into a fixed number of buckets. Texts that share words get similar vectors."""

    model = "scripted-hashing"
    digest = "scripted"

    async def documents(self, texts: Sequence[str], progress: Progress | None = None) -> EmbedResult:
        vectors = [_hash(text) for text in texts]
        if progress is not None:
            await progress(len(texts), len(texts))
        return EmbedResult(vectors=vectors, cached=0, embedded=len(texts), shortened=0)

    async def query(self, text: str) -> list[float]:
        described = {
            "gen_ai.operation.name": "embeddings",
            "gen_ai.provider.name": "scripted",
            "gen_ai.request.model": self.model,
        }
        with span(f"embeddings {self.model}", "embedding", **described):
            return _hash(text).tolist()


def _hash(text: str) -> Vector:
    vector = array("f", bytes(4 * _DIMENSIONS))
    for term in index_terms(text):
        if term in STOP_WORDS:
            continue
        digest = hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % _DIMENSIONS
        vector[bucket] += 1.0 if digest[4] & 1 else -1.0
    length = math.sqrt(sum(value * value for value in vector))
    if length == 0:
        # Neo4j refuses to store a zero vector for cosine similarity.
        vector[0] = length = 1.0
    return array("f", (value / length for value in vector))


class ScriptedChat:
    """Answers the agent's prompts by rule, with a plan that passes the check.

    ``answers`` are given first, in their order. Tests use them for what the rules never do: a wrong name, an answer
    that was cut off, a server that fails.
    """

    provider: Provider = "scripted"
    name = "scripted-fixture"

    def __init__(self, answers: Iterable[Reply | Exception] = ()) -> None:
        self.answers = list(answers)

    def answer(
        self, prompt: str, *, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> ChatStream:
        """It has nothing to say about how likely the ``choices`` were."""
        stats = ChatStats()

        async def pieces() -> AsyncGenerator[str]:
            reply = self.answers.pop(0) if self.answers else Reply(json.dumps(_by_rule(prompt, schema)), "stop")
            if isinstance(reply, Exception):
                raise reply
            size = len(reply.text) // 5 + 1
            for start in range(0, len(reply.text), size):
                await asyncio.sleep(0)
                yield reply.text[start : start + size]
            stats.finish_reason = reply.finish_reason

        return ChatStream(pieces(), stats)

    async def digest(self) -> str | None:
        return None


def _by_rule(prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
    if "steps" in schema["properties"]:
        return _plan(prompt.rpartition("YOUR TASK")[2], schema["properties"])
    return {id: _judgement(id) for id in schema["properties"]}


def _judgement(id: EvidenceId) -> dict[str, str]:
    if id == "E01":
        return {"why": _says("This is the best match for the ticket."), "change": "yes"}
    return {"why": _says("Other code matches the ticket better."), "change": "no"}


def _plan(task: str, properties: dict[str, Any]) -> dict[str, Any]:
    """A step for every edit, one for the checks, and one more when a reviewer has asked for something."""
    allowed: list[EvidenceId] = properties["risks"]["items"]["properties"]["evidence"]["enum"]
    labels = re.findall(r"^(E\d\d) (edit|check): (`.+?`(?: in `.+?`)?)\.", task, re.MULTILINE)
    edits = [(id, place) for id, role, place in labels if role == "edit"]
    checks = [id for id, role, _ in labels if role == "check"]
    if len(edits) <= 4:
        steps = [_step([id], f"Change {place}.") for id, place in edits]
    else:  # six steps are allowed, with three pieces each
        steps = [_step([id for id, _ in edits[n : n + 3]], "Change these.") for n in range(0, len(edits), 3)]
    if checks:
        steps.append(_step(checks[:3], "Check that what uses the changed code still works."))
    if "The reviewer wrote:" in task or not steps:
        steps.append(_step(allowed[:1], "Do what the reviewer has asked for."))
    return {
        "steps": steps,
        "new_names": [],
        "risks": [{"evidence": allowed[0], "text": _says("Something may rely on the old behaviour.")}],
        "questions": [_says("Does anything outside of this repository depend on it?")],
    }


def _step(targets: Sequence[EvidenceId], action: str) -> dict[str, Any]:
    return {"targets": list(targets), "action": _says(action)}


def _says(text: str) -> str:
    return f"[scripted] {text}"
