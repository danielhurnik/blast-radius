"""Makes sure an Ollama server answers, and starts one if nobody else has.

A server that is already running belongs to the user: it is used, but never stopped or configured.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from blast_radius.errors import Unavailable
from blast_radius.ollama import OllamaClient, Placement
from blast_radius.runtime.job import ends_with_us
from blast_radius.settings import Settings

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_START_SECONDS = 30.0


def find_ollama() -> Path | None:
    on_path = shutil.which("ollama")
    if on_path:
        return Path(on_path)
    programs = os.environ.get("LOCALAPPDATA")
    default = Path(programs) / "Programs" / "Ollama" / "ollama.exe" if programs else None
    return default if default and default.is_file() else None


async def ensure_ollama(client: OllamaClient, settings: Settings, log: Path) -> subprocess.Popen[bytes] | None:
    """Returns the process if we had to start it, so that the caller stops it again."""
    if await client.version() is not None:
        return None
    process = _launch(settings, log)
    deadline = time.monotonic() + _START_SECONDS
    try:
        while await client.version() is None:
            if process.poll() is not None or time.monotonic() > deadline:
                raise Unavailable(f"Ollama did not start. Its messages are in .local/logs/{log.name}.")
            await asyncio.sleep(0.3)
    except BaseException:
        process.kill()
        raise
    return process


def _launch(settings: Settings, log: Path) -> subprocess.Popen[bytes]:
    exe = find_ollama()
    if exe is None:
        raise Unavailable(
            "Ollama is not installed. Get it from https://ollama.com/download, "
            "or add --scripted to see everything with canned answers."
        )
    # The rest is inherited on purpose: on some graphics cards Ollama only uses the GPU because of a variable the user
    # has set.
    env = {**os.environ, "OLLAMA_HOST": urlsplit(settings.ollama_url).netloc, "OLLAMA_NO_CLOUD": "1"}
    with log.open("ab") as output:
        return ends_with_us(
            subprocess.Popen(
                [str(exe), "serve"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=_NO_WINDOW,
            )
        )


async def warm_up(client: OllamaClient, settings: Settings) -> Placement | None:
    """Load both models the way the agent will use them, so that the first answer does not wait for the disk."""
    await client.model(settings.embedding_model)
    await client.model(settings.chat_model)
    await client.embed(settings.embedding_model, ["search_query: warm up"])
    warm = client.chat(
        settings.chat_model,
        [{"role": "user", "content": "Say ok."}],
        schema=None,
        num_ctx=settings.num_ctx,
        max_tokens=1,
        seed=settings.seed,
    )
    async for _ in warm:
        pass
    return await client.placement(settings.chat_model)
