"""Runs the API with uvicorn, and gets it to stop.

uvicorn waits for open connections before it runs any clean-up of the application, and an event stream never ends by
itself. So the streams have to be told first, at the moment the signal to stop arrives.
"""

from __future__ import annotations

import asyncio
import signal
import socket
import sys
import threading
from contextlib import suppress
from types import FrameType

import uvicorn
from fastapi import FastAPI

from blast_radius.api.app import create_app
from blast_radius.paths import Paths
from blast_radius.runtime.egress import refuse_remote_connections
from blast_radius.services import Services
from blast_radius.settings import LOOPBACK, Settings


class _Server(uvicorn.Server):
    def __init__(self, app: FastAPI, config: uvicorn.Config) -> None:
        super().__init__(config)
        self._app = app
        self._loop: asyncio.AbstractEventLoop | None = None

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        self._loop = asyncio.get_running_loop()
        await super().startup(sockets=sockets)

    def stop(self) -> None:
        """Can be called from any thread."""
        self._end_streams()
        self.should_exit = True

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:  # Ctrl+C and Ctrl+Break
        self._end_streams()
        super().handle_exit(sig, frame)

    def _end_streams(self) -> None:
        services: Services | None = getattr(self._app.state, "services", None)
        if services is None or self._loop is None or self._loop.is_closed():
            return
        hub = services.hub
        self._loop.call_soon_threadsafe(lambda: asyncio.ensure_future(hub.close()))


def serve(
    settings: Settings,
    paths: Paths,
    *,
    scripted: bool = False,
    supervised: bool = False,
    autopilot_token: str | None = None,
) -> None:
    """Serve until Ctrl+C, or, when supervised, until the parent closes our standard input or disappears."""
    refuse_remote_connections()
    app = create_app(
        lambda: Services.open(settings, paths, scripted=scripted),
        settings=settings,
        paths=paths,
        autopilot_token=autopilot_token,
    )
    server = _Server(
        app,
        uvicorn.Config(
            app,
            host=LOOPBACK,
            port=settings.api_port,
            http="h11",
            loop="asyncio",
            lifespan="on",
            log_level="warning",
            access_log=False,
            server_header=False,
            timeout_graceful_shutdown=5,
        ),
    )
    if supervised:
        threading.Thread(target=_stop_with_parent, args=(server,), daemon=True, name="stdin").start()
    for name in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            # uvicorn raises the signal again after it has stopped; without a handler that would end us with an error.
            signal.signal(getattr(signal, name), lambda *_: None)
    with suppress(KeyboardInterrupt):
        server.run()


def _stop_with_parent(server: _Server) -> None:
    # Windows has no signal that a parent can send to one child politely, so the parent holds our stdin open instead.
    while sys.stdin.buffer.read(4096):
        pass
    server.stop()
