"""A small client for the Ollama server on this machine.

It talks to the HTTP API directly because three things matter here that wrappers hide: an over-long text must be an
error and not a silently shortened one (``truncate: false``), every request must carry the same ``num_ctx`` and
``num_batch`` (a different value makes Ollama reload the model), and models that Ollama would forward to its cloud must
be refused.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import AsyncGenerator, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Self

import httpx

from blast_radius.errors import BlastError, Unavailable

EMBED_CONTEXT = 2048
"""nomic-embed-text advertises 8192 tokens; the build Ollama ships stops at 2048."""

_BATCH = 1536
"""Tokens that the chat model reads at a time. Measured with gemma3:4b on an RX 6600 XT and 3,300 tokens of prompt:
585 tokens per second read and 38 written, against 295 and 20 with Ollama's own value of 1024. More brings nothing."""

_ALTERNATIVES = 12
"""For how many of the most likely tokens the server tells how likely they were."""


class ContextOverflow(BlastError):
    """The text does not fit the model's context window."""

    code = "context_overflow"
    status = 422


@dataclass(frozen=True, slots=True)
class ModelInfo:
    name: str
    digest: str


@dataclass(frozen=True, slots=True)
class Placement:
    """The model that is loaded right now, and where it runs. Below 100 percent, part of it is on the CPU."""

    digest: str
    """Proof of what answered: it comes from the running model, not from configuration."""
    gpu_percent: int
    context: int


@dataclass(slots=True)
class ChatStats:
    input_tokens: int = 0
    output_tokens: int = 0
    load_ms: float = 0.0
    generate_ms: float = 0.0
    finish_reason: str = ""
    likelihood: dict[str, float] = field(default_factory=dict)
    """For each of the ``choices``, the logarithm of its probability where the answer has one of them, the last time if
    it has several. A choice that was too unlikely to be reported gets the lowest value that was."""

    @property
    def tokens_per_second(self) -> float | None:
        return self.output_tokens / (self.generate_ms / 1000) if self.generate_ms else None


@dataclass(slots=True)
class ChatStream:
    """Iterate to receive text as it is generated; ``stats`` is filled in when the stream ends."""

    _pieces: AsyncGenerator[str]
    stats: ChatStats = field(default_factory=ChatStats)

    def __aiter__(self) -> AsyncGenerator[str]:
        return self._pieces


def is_cloud_model(name: str) -> bool:
    """Ollama forwards ``<name>:cloud`` and ``<name>-cloud`` to ollama.com. Those would send code away."""
    tag = name.strip().lower().rpartition(":")[2] if ":" in name else ""
    return tag == "cloud" or ("/" not in tag and tag.endswith("-cloud")) or name.lower().endswith("-cloud")


def _full_name(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


class OllamaClient:
    def __init__(self, base_url: str, *, keep_alive: str = "30m", timeout_s: float = 600.0) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url,
            # Reading may take long: loading a model from a cold disk, or a graphics card shared with a game.
            timeout=httpx.Timeout(timeout_s, connect=3.0),
            trust_env=False,
        )
        self._keep_alive = keep_alive

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._http.aclose()

    async def version(self) -> str | None:
        """Version string, or None when no server answers."""
        try:
            reply = await self._http.get("/api/version", timeout=2.0)
            return str(reply.json()["version"])
        except (httpx.HTTPError, ValueError, KeyError):
            return None

    async def model(self, name: str) -> ModelInfo:
        """Look up an installed model, refusing anything that is not stored and run on this machine."""
        if is_cloud_model(name):
            raise Unavailable(f"{name} runs in Ollama's cloud. Blast Radius only uses models on this machine.")
        reply = await self._call("GET", "/api/tags")
        wanted = _full_name(name)
        for entry in reply.json()["models"]:
            if entry["name"] == wanted:
                if entry.get("remote_host") or entry.get("remote_model"):
                    raise Unavailable(f"{name} is a stub that forwards to {entry.get('remote_host')}.")
                return ModelInfo(name=wanted, digest=entry["digest"])
        raise Unavailable(f"The model {name} is not installed. Run `ollama pull {name}` once, then try again.")

    async def placement(self, name: str) -> Placement | None:
        """Where the model is loaded right now, or None if it is not."""
        reply = await self._call("GET", "/api/ps")
        for entry in reply.json()["models"]:
            if entry["name"] == _full_name(name):
                size = entry.get("size") or 0
                percent = round(100 * entry.get("size_vram", 0) / size) if size else 0
                return Placement(digest=entry["digest"], gpu_percent=percent, context=entry.get("context_length", 0))
        return None

    async def embed(self, model: str, texts: Sequence[str]) -> list[list[float]]:
        """Unit-length vectors, one per text. Texts must not be empty and must carry their task prefix already."""
        reply = await self._call(
            "POST",
            "/api/embed",
            {
                "model": _full_name(model),
                "input": list(texts),
                "truncate": False,
                "keep_alive": self._keep_alive,
                "options": {"num_ctx": EMBED_CONTEXT},
            },
        )
        vectors: list[list[float]] = reply.json()["embeddings"]
        if len(vectors) != len(texts):
            raise Unavailable(f"Ollama returned {len(vectors)} vectors for {len(texts)} texts.")
        return vectors

    def chat(
        self,
        model: str,
        messages: Sequence[dict[str, str]],
        *,
        schema: dict[str, Any] | None,
        num_ctx: int,
        max_tokens: int,
        seed: int,
        choices: Sequence[str] = (),
    ) -> ChatStream:
        """Generate an answer. With ``schema``, decoding is limited to JSON of that shape. With ``choices``, some words
        in lower case, the stats say how likely each of them was.

        Do not add a ``shift`` option: Ollama counts it as a different configuration and reloads the model.

        Closing the iteration early (``aclosing``) closes the connection, and Ollama stops generating when that happens.
        """
        body: dict[str, Any] = {
            "model": _full_name(model),
            "messages": list(messages),
            "stream": True,
            "truncate": False,
            "keep_alive": self._keep_alive,
            "options": {
                "num_ctx": num_ctx,
                "num_batch": _BATCH,
                "num_predict": max_tokens,
                "temperature": 0,
                "seed": seed,
            },
        }
        if schema is not None:
            body["format"] = schema
        if choices:
            body |= {"logprobs": True, "top_logprobs": _ALTERNATIVES}
        stats = ChatStats()

        async def pieces() -> AsyncGenerator[str]:
            started = time.perf_counter()
            try:
                async with self._http.stream("POST", "/api/chat", json=body) as reply:
                    if reply.status_code >= 400:
                        raise _error(reply.status_code, (await reply.aread()).decode("utf-8", "replace"))
                    async for line in reply.aiter_lines():
                        if not line:
                            continue
                        part = json.loads(line)
                        if "error" in part:
                            raise _error(500, line)
                        text = part.get("message", {}).get("content", "")
                        for token in part.get("logprobs") or ():
                            if _word(token) in choices:
                                stats.likelihood = _likelihood(token["top_logprobs"], choices)
                        if text:
                            yield text
                        if part.get("done"):
                            stats.input_tokens = part.get("prompt_eval_count", 0)
                            stats.output_tokens = part.get("eval_count", 0)
                            stats.load_ms = part.get("load_duration", 0) / 1e6
                            stats.generate_ms = part.get("eval_duration", 0) / 1e6
                            stats.finish_reason = part.get("done_reason", "")
            except httpx.TimeoutException as error:
                waited = time.perf_counter() - started
                raise Unavailable(f"Ollama sent nothing for {waited:.0f} seconds.") from error
            except httpx.TransportError as error:
                raise Unavailable("Lost the connection to Ollama. Is it still running?") from error

        return ChatStream(pieces(), stats)

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        try:
            reply = await self._http.request(method, path, json=body)
        except httpx.TimeoutException as error:
            raise Unavailable("Ollama did not answer in time.") from error
        except httpx.TransportError as error:
            raise Unavailable("Ollama is not running. Start it, or run `npm run doctor` to see why.") from error
        if reply.status_code >= 400:
            raise _error(reply.status_code, reply.text)
        return reply


def _likelihood(alternatives: Iterable[dict[str, Any]], choices: Sequence[str]) -> dict[str, float]:
    """The same word can be several tokens: with a space, with a quotation mark, with a capital letter."""
    found: dict[str, float] = {}
    lowest = 0.0
    for token in alternatives:
        word, value = _word(token), token["logprob"]
        lowest = min(lowest, value)
        if word in choices:
            found[word] = math.log(math.exp(found[word]) + math.exp(value)) if word in found else value
    return {choice: found.get(choice, lowest) for choice in choices}


def _word(token: dict[str, Any]) -> str:
    return str(token["token"]).strip(" \"'").lower()


def _error(status: int, body: str) -> BlastError:
    try:
        message = str(json.loads(body)["error"])
    except (ValueError, KeyError, TypeError):
        message = body[:300]
    if "context length" in message or "context window" in message or "exceeds the available context" in message:
        return ContextOverflow(message)
    return Unavailable(f"Ollama answered {status}: {message}")
