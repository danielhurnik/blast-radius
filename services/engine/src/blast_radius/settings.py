"""Configuration from ``BLAST_*`` environment variables or a ``.env`` file in the project root.

Every address must be on this machine. A single wrong value here would send source code to another host, so a
non-loopback address stops the start-up unless ``BLAST_ALLOW_NONLOCAL=1`` says it is intended.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Self
from urllib.parse import urlsplit, urlunsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from blast_radius.errors import NonLocalAddress
from blast_radius.paths import Paths, find_root

LOOPBACK = "127.0.0.1"
_LOOPBACK_NAMES = {LOOPBACK, "localhost", "::1"}


def loopback_url(url: str, *, allow_nonlocal: bool, name: str) -> str:
    """Return ``url`` with its host spelled ``127.0.0.1``, or refuse it when it points at another machine."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in _LOOPBACK_NAMES:
        port = f":{parts.port}" if parts.port else ""
        return urlunsplit((parts.scheme, f"{LOOPBACK}{port}", parts.path.rstrip("/"), "", ""))
    if allow_nonlocal:
        return url.rstrip("/")
    raise NonLocalAddress(
        f"{name} points at {host or url!r}, which is not this machine. Blast Radius keeps code local; "
        "set BLAST_ALLOW_NONLOCAL=1 only if you really want to send it there."
    )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BLAST_", extra="ignore")

    # Services. Ports are preferences: the supervisor moves to the next free one and records what it used.
    api_port: int = Field(default=8787, ge=1024, le=65535)
    bolt_port: int = Field(default=17687, ge=1024, le=65535)
    ollama_url: str = "http://127.0.0.1:11434"
    allow_nonlocal: bool = False

    # Models
    chat_model: str = "gemma3:4b"
    embedding_model: str = "nomic-embed-text"
    seed: int = 7
    num_ctx: int = Field(default=8192, ge=2048, le=131072, description="Context window of the chat model, in tokens.")
    keep_alive: str = "30m"

    # Limits for repositories that may be large or hostile
    max_file_bytes: int = 1_000_000
    max_files: int = 20_000
    max_total_bytes: int = 200_000_000
    max_chunks: int = 50_000

    # Behaviour
    trace_content: bool = Field(default=True, description="Keep prompts and answers in the local trace.")
    dev: bool = Field(default=False, description="Accept requests from the Vite dev server.")
    dev_port: int = 5175
    demo: bool = Field(default=False, description="Set by the demo command.")
    java_home: str | None = None

    @model_validator(mode="after")
    def _keep_local(self) -> Self:
        self.ollama_url = loopback_url(self.ollama_url, allow_nonlocal=self.allow_nonlocal, name="BLAST_OLLAMA_URL")
        return self

    @property
    def bolt_uri(self) -> str:
        return f"bolt://{LOOPBACK}:{self.bolt_port}"

    @property
    def api_url(self) -> str:
        return f"http://{LOOPBACK}:{self.api_port}"


@lru_cache(maxsize=1)
def project_paths() -> Paths:
    return Paths(find_root())


@lru_cache(maxsize=1)
def load_settings() -> Settings:
    return Settings(_env_file=project_paths().root / ".env")
