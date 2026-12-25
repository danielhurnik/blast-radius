"""What the agent needs from a language model."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from blast_radius.models.domain import Provider
from blast_radius.ollama import ChatStream, OllamaClient
from blast_radius.settings import Settings


class ChatModel(Protocol):
    @property
    def provider(self) -> Provider: ...
    @property
    def name(self) -> str: ...
    def answer(
        self, prompt: str, *, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> ChatStream:
        """Generate JSON of the given shape. Raises ``ContextOverflow`` while iterating if the prompt is too long.
        ``choices`` are words of the answer whose likelihood is wanted; see ``ChatStats``."""
        ...

    async def digest(self) -> str | None:
        """Digest of the model that is loaded right now, asked from the server; None for scripted answers."""
        ...


class OllamaChat:
    """The configured chat model on this machine's Ollama."""

    provider: Provider = "ollama"

    def __init__(self, client: OllamaClient, settings: Settings) -> None:
        self._client = client
        self._settings = settings

    @property
    def name(self) -> str:
        return self._settings.chat_model

    def answer(
        self, prompt: str, *, schema: dict[str, Any], max_tokens: int, choices: Sequence[str] = ()
    ) -> ChatStream:
        return self._client.chat(
            self._settings.chat_model,
            [{"role": "user", "content": prompt}],
            schema=schema,
            num_ctx=self._settings.num_ctx,
            max_tokens=max_tokens,
            seed=self._settings.seed,
            choices=choices,
        )

    async def digest(self) -> str | None:
        placement = await self._client.placement(self._settings.chat_model)
        return placement.digest if placement else None
