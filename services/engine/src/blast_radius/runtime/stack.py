"""Runs Neo4j, Ollama and the API as child processes, and keeps them running.

    this process                 owns everything below and holds the lock of the project folder
      java  (Neo4j)              a derived store: if it cannot be brought up, it is emptied and filled again
      ollama serve               only if nobody else runs one
      python -m blast_radius serve --supervised     the API; it stops when its standard input is closed

The API answers long before the others do and says what is still missing, so a browser never waits in front of a blank
page.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Self

import psutil
from neo4j.exceptions import AuthError

from blast_radius.api import autopilot
from blast_radius.client import BlastClient
from blast_radius.errors import Unavailable
from blast_radius.graph.store import connect, server_version
from blast_radius.ollama import OllamaClient
from blast_radius.paths import Paths
from blast_radius.runtime.instance import announce
from blast_radius.runtime.java import find_java
from blast_radius.runtime.job import ends_with_us
from blast_radius.runtime.leftovers import end, ours
from blast_radius.runtime.neo4j_server import Neo4jServer
from blast_radius.runtime.ollama_server import ensure_ollama, warm_up
from blast_radius.runtime.ports import first_free
from blast_radius.services import Services
from blast_radius.settings import Settings

Say = Callable[[str], None]

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NEO4J_SECONDS = 120.0
_API_SECONDS = 40.0
_CRASHES = 3
"""A service that has stopped by itself this often is not started again."""
_LOG_LIMIT = 5_000_000


@dataclass(frozen=True, slots=True)
class Restart:
    """What happened when the API was ended on purpose. Shown on screen as proof that it really was."""

    old_pid: int
    new_pid: int
    seconds: float


class Stack:
    def __init__(self, settings: Settings, paths: Paths, neo4j: Neo4jServer, *, scripted: bool, say: Say) -> None:
        self._settings = settings
        self._paths = paths
        self._scripted = scripted
        self._say = say
        self._neo4j = neo4j
        self._api: subprocess.Popen[bytes] | None = None
        self._ollama: subprocess.Popen[bytes] | None = None
        self._models_loaded = asyncio.Event()
        self._restarting = asyncio.Lock()
        self._token = secrets.token_hex(16)
        self.client = BlastClient(settings.api_url, autopilot_token=self._token)
        """What it asks for is recorded as the autopilot's doing, never as a person's."""

    @property
    def url(self) -> str:
        return self._settings.api_url

    @classmethod
    @asynccontextmanager
    async def open(cls, settings: Settings, paths: Paths, *, scripted: bool, say: Say) -> AsyncIterator[Self]:
        """Start everything and stop it again at the end. The API answers from the beginning; :meth:`ready` waits for
        the rest. A service that cannot be kept running ends the block with the reason."""
        paths.ensure()
        end(ours(paths))
        settings = settings.model_copy(
            update={"api_port": _pick(settings.api_port, say), "bolt_port": _pick(settings.bolt_port, say)}
        )
        java = await asyncio.to_thread(find_java, paths, settings.java_home)
        neo4j = Neo4jServer(paths.neo4j, java_home=java.home, port=settings.bolt_port)
        stack = cls(settings, paths, neo4j, scripted=scripted, say=say)
        try:
            password = await asyncio.to_thread(neo4j.prepare)  # before the API starts, because it reads the password
            neo4j.start()
            await stack._start_api()
            announce(paths, api_port=settings.api_port, bolt_port=settings.bolt_port)
            async with asyncio.TaskGroup() as tasks:
                services = [
                    tasks.create_task(stack._keep_neo4j(password)),
                    tasks.create_task(stack._keep_api()),
                    tasks.create_task(stack._load_models()),
                ]
                yield stack
                for service in services:
                    service.cancel()
        finally:
            await stack.client.close()
            await asyncio.to_thread(stack._stop)

    async def ready(self) -> None:
        """Wait until a ticket can be analysed."""
        await self._models_loaded.wait()
        while True:
            with suppress(Unavailable):
                parts = (await self.client.system()).components
                if all(part.state == "ready" for part in parts if part.name != "demo_index"):
                    return
            await asyncio.sleep(0.3)

    # -- Neo4j --------------------------------------------------------------------------------------------------------

    async def _keep_neo4j(self, password: str) -> None:
        for _ in range(_CRASHES):
            started = time.monotonic()
            if not await self._neo4j_accepts(password):
                # Whatever is wrong with the store, it holds nothing that cannot be made again.
                self._say("Neo4j does not start with its present data. Emptying it; the index will be built again.")
                password = await asyncio.to_thread(self._neo4j.reset)
                self._neo4j.start()
                if not await self._neo4j_accepts(password):
                    break
                await self.restart_api()  # it has read the old password
            self._say(f"Neo4j is ready ({time.monotonic() - started:.0f} s).")
            await _has_ended(self._neo4j.process)
            self._say("Neo4j has stopped by itself. Starting it again.")
            self._neo4j.start()
        raise Unavailable(f"Neo4j does not keep running. Its last messages:\n{self._neo4j.last_log_lines(15)}")

    async def _neo4j_accepts(self, password: str) -> bool:
        """False if the server ends, refuses the password or takes too long."""
        deadline = time.monotonic() + _NEO4J_SECONDS
        async with connect(self._neo4j.uri, password) as driver:
            while self._neo4j.exit_code() is None and time.monotonic() < deadline:
                try:
                    if await server_version(driver) is not None:
                        return True
                except AuthError:
                    return False
                await asyncio.sleep(0.5)
        return False

    # -- models -------------------------------------------------------------------------------------------------------

    async def _load_models(self) -> None:
        if not self._scripted:
            started = time.monotonic()
            async with OllamaClient(self._settings.ollama_url, keep_alive=self._settings.keep_alive) as client:
                self._ollama = await ensure_ollama(client, self._settings, self._log("ollama.log"))
                loaded = await warm_up(client, self._settings)
            on_gpu = f", {loaded.gpu_percent}% of it on the graphics card" if loaded else ""
            self._say(f"{self._settings.chat_model} is loaded{on_gpu} ({time.monotonic() - started:.0f} s).")
        self._models_loaded.set()

    # -- the API ------------------------------------------------------------------------------------------------------

    async def _keep_api(self) -> None:
        crashes = 0
        while True:
            await asyncio.sleep(0.5)
            async with self._restarting:
                if self._api is not None and self._api.poll() is None:
                    continue
                crashes += 1
                if crashes > _CRASHES:
                    raise Unavailable("The API keeps stopping. Its messages are in .local/logs/api.log.")
                self._say("The API has stopped by itself. Starting it again.")
                await self._start_api()

    async def _start_api(self) -> int:
        """Returns the id of the process that answers. ``Popen.pid`` is only the launcher of the virtual environment."""
        api = self._api = self._launch_api()
        deadline = time.monotonic() + _API_SECONDS
        while api.poll() is None and time.monotonic() < deadline:
            with suppress(Unavailable):
                return (await self.client.health()).pid
            await asyncio.sleep(0.1)
        raise Unavailable("The API does not start. Its messages are in .local/logs/api.log.")

    def _launch_api(self) -> subprocess.Popen[bytes]:
        env = {
            **os.environ,
            "BLAST_ROOT": str(self._paths.root),
            "BLAST_API_PORT": str(self._settings.api_port),
            "BLAST_BOLT_PORT": str(self._settings.bolt_port),
            "BLAST_DEMO": str(self._settings.demo),
            autopilot.VARIABLE: self._token,
        }
        command = [sys.executable, "-X", "utf8", "-m", "blast_radius", "serve", "--supervised"]
        with self._log("api.log").open("ab") as output:
            return ends_with_us(
                subprocess.Popen(
                    [*command, "--scripted"] if self._scripted else command,
                    cwd=self._paths.root,
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=_NO_WINDOW,
                )
            )

    async def restart_api(self) -> Restart:
        """End the API without any warning, the way a crash would, and start a new one."""
        async with self._restarting:
            old = (await self.client.health()).pid
            started = time.monotonic()
            assert self._api is not None
            await asyncio.to_thread(end, [psutil.Process(self._api.pid)])
            new = await self._start_api()
        return Restart(old_pid=old, new_pid=new, seconds=time.monotonic() - started)

    # -- stopping -----------------------------------------------------------------------------------------------------

    def _stop(self) -> None:
        if self._api is not None and self._api.poll() is None:
            assert self._api.stdin is not None
            self._api.stdin.close()  # the sign to stop
            try:
                self._api.wait(timeout=8)
            except subprocess.TimeoutExpired:
                end([psutil.Process(self._api.pid)])
        self._neo4j.stop()
        if self._ollama is not None and self._ollama.poll() is None:
            end([psutil.Process(self._ollama.pid)])  # it runs one more process for every model

    def _log(self, name: str) -> Path:
        file = self._paths.logs / name
        if file.exists() and file.stat().st_size > _LOG_LIMIT:
            file.unlink()
        return file


@asynccontextmanager
async def without_the_page(settings: Settings, paths: Paths, *, say: Say) -> AsyncIterator[Services]:
    """Neo4j, Ollama and the engine inside this process. For the evals, which need no API and nobody to look at it."""
    paths.ensure()
    end(ours(paths))
    settings = settings.model_copy(update={"bolt_port": _pick(settings.bolt_port, say)})
    java = await asyncio.to_thread(find_java, paths, settings.java_home)
    neo4j = Neo4jServer(paths.neo4j, java_home=java.home, port=settings.bolt_port)
    ollama: subprocess.Popen[bytes] | None = None
    try:
        await asyncio.to_thread(neo4j.prepare)
        neo4j.start()
        async with OllamaClient(settings.ollama_url, keep_alive=settings.keep_alive) as client:
            ollama = await ensure_ollama(client, settings, paths.logs / "ollama.log")
        async with Services.open(settings, paths) as services:
            await services.prepare_graph(give_up_after=_NEO4J_SECONDS)
            yield services
    finally:
        await asyncio.to_thread(neo4j.stop)
        if ollama is not None and ollama.poll() is None:
            await asyncio.to_thread(end, [psutil.Process(ollama.pid)])


def _pick(preferred: int, say: Say) -> int:
    port = first_free(preferred)
    if port != preferred:
        say(f"Port {preferred} is in use, taking {port} instead.")
    return port


async def _has_ended(process: subprocess.Popen[bytes] | None) -> None:
    ended = process is None
    while not ended:
        await asyncio.sleep(1)
        ended = process is None or process.poll() is not None
