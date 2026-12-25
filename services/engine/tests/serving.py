"""Runs the API on a real port, inside the event loop of a test."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import cast

import uvicorn

from blast_radius.api.app import create_app
from blast_radius.api.server import _Server
from blast_radius.paths import Paths
from blast_radius.services import Services
from blast_radius.settings import Settings


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


async def until(condition: Callable[[], bool], *, seconds: float = 10) -> None:
    async with asyncio.timeout(seconds):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


@asynccontextmanager
async def serving(services: object, paths: Paths, port: int) -> AsyncIterator[_Server]:
    """``services`` needs only the parts that the test touches. Stopping closes its hub, as it does in the product."""

    @asynccontextmanager
    async def opened() -> AsyncIterator[Services]:
        yield cast(Services, services)

    app = create_app(opened, settings=Settings(api_port=port), paths=paths)
    server = _Server(app, uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical", http="h11"))
    running = asyncio.create_task(server.serve())
    await until(lambda: server.started)
    try:
        yield server
    finally:
        server.stop()
        await running
