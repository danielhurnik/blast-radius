"""Calls of the model from inside a step: shown while they run, traced, and added up.

What a call has cost belongs to the run and not to the step, because it goes into the brief that is signed.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from contextlib import aclosing
from typing import Any

from opentelemetry.util.types import AnyValue

from blast_radius.agent.answers import Reply
from blast_radius.agent.journal import Step
from blast_radius.agent.llm import ChatModel
from blast_radius.agent.state import Usage
from blast_radius.errors import Unavailable
from blast_radius.models.events import LlmDelta, LlmFinished, LlmStarted
from blast_radius.ollama import ChatStats, ChatStream
from blast_radius.tracing import ANSWER, PROMPT, span

_BATCH_S = 0.15
"""An answer has hundreds of pieces. The page needs a few per second."""


class Calls:
    def __init__(self, chat: ChatModel, step: Step, usage: Usage) -> None:
        self._chat = chat
        self._step = step
        self.usage = usage

    async def ask(self, prompt: str, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()) -> Reply:
        """Can be passed on as an ``Ask``."""
        await self._step.send(LlmStarted, step=self._step.name)
        stream = self._chat.answer(prompt, schema=schema, max_tokens=max_tokens, choices=choices)
        described = {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": self._chat.provider,
            "gen_ai.request.model": self._chat.name,
            "gen_ai.request.max_tokens": max_tokens,
            PROMPT: _message("user", prompt),
        }
        started = time.perf_counter()
        with span(f"chat {self._chat.name}", "llm", **described) as traced:
            text = await self._receive(stream)
            traced.set_attributes(
                {
                    ANSWER: _message("assistant", text),
                    "gen_ai.response.finish_reasons": [stream.stats.finish_reason],
                    "gen_ai.usage.input_tokens": stream.stats.input_tokens,
                    "gen_ai.usage.output_tokens": stream.stats.output_tokens,
                }
            )
        ms = (time.perf_counter() - started) * 1000
        await self._step.send(
            LlmFinished,
            step=self._step.name,
            input_tokens=stream.stats.input_tokens,
            output_tokens=stream.stats.output_tokens,
            tokens_per_second=stream.stats.tokens_per_second,
            ms=ms,
        )
        await self._count(stream.stats, ms)
        return Reply(text, stream.stats.finish_reason, stream.stats.likelihood)

    async def _receive(self, stream: ChatStream) -> str:
        text, sent, last = "", 0, time.perf_counter()
        async with aclosing(aiter(stream)) as pieces:
            async for piece in pieces:
                text += piece
                if time.perf_counter() - last >= _BATCH_S:
                    await self._step.send(LlmDelta, step=self._step.name, text=text[sent:])
                    sent, last = len(text), time.perf_counter()
        if text[sent:]:
            await self._step.send(LlmDelta, step=self._step.name, text=text[sent:])
        return text

    async def _count(self, stats: ChatStats, ms: float) -> None:
        """Only a model that has just answered is certainly loaded, so this is the moment to ask which one it was."""
        used, digest = self.usage, await self._chat.digest()
        if digest and used.model_digest and digest != used.model_digest:
            raise Unavailable(
                f"{self._chat.name} was replaced by another version while this run was going on. Start a new run, so "
                "that one model writes all of it."
            )
        self.usage = Usage(
            model_digest=digest or used.model_digest,
            input_tokens=used.input_tokens + stats.input_tokens,
            output_tokens=used.output_tokens + stats.output_tokens,
            generate_ms=used.generate_ms + stats.generate_ms,
            ms=used.ms + ms,
        )


def _message(role: str, text: str) -> AnyValue:
    return [{"role": role, "parts": [{"type": "text", "content": text}]}]
