"""A run's event log over Server-Sent Events: first what already happened, then what happens next.

The sequence number is the event id, so a browser that lost the connection, or whose server was restarted, continues
exactly where it stopped. Nothing is buffered in memory.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Path, Query, Request
from fastapi.sse import ServerSentEvent

from blast_radius.errors import BlastError
from blast_radius.models.events import RUN_EVENT, TERMINAL_EVENTS
from blast_radius.services import Services

_ENDED = {"approved", "closed", "failed", "cancelled"}
_MAX_STREAMS = 8
_HEARTBEAT_S = 10.0


class TooManyStreams(BlastError):
    code = "too_many_streams"
    status = 503


async def cursor(
    request: Request,
    run_id: Annotated[str, Path()],
    last_event_id: Annotated[int | None, Header(ge=0)] = None,
    after: Annotated[int | None, Query(ge=0, description="Like Last-Event-ID, for clients without headers.")] = None,
) -> int:
    """Everything that can still go wrong with a status code happens here; the stream itself starts with a 200."""
    services: Services = request.app.state.services
    seen = last_event_id if last_event_id is not None else (after or 0)
    record = await services.runs.record(run_id)
    if record.status in _ENDED and not await services.runs.events(run_id, after=seen):
        raise HTTPException(204)  # tells EventSource to stop reconnecting
    if request.app.state.streams >= _MAX_STREAMS:
        raise TooManyStreams("Too many pages are following runs. Close one of them.")
    return seen


async def follow(request: Request, run_id: str, seen: int) -> AsyncGenerator[ServerSentEvent]:
    services: Services = request.app.state.services
    hub = services.hub
    request.app.state.streams += 1
    try:
        yield ServerSentEvent(comment="open", retry=1000)
        while not hub.closing:
            version = hub.version  # before reading the log, or a wake-up in between would be lost
            events = await services.runs.events(run_id, after=seen)
            for event in events:
                seen = event.seq
                payload = RUN_EVENT.dump_json(event).decode("utf-8")
                # No event name: a browser would silently drop every type it has no listener for.
                yield ServerSentEvent(raw_data=payload, id=str(event.seq))
                if event.type in TERMINAL_EVENTS:
                    return
            if not events and not await hub.wait(version, _HEARTBEAT_S):
                yield ServerSentEvent(comment="still here")
    finally:
        request.app.state.streams -= 1


Cursor = Annotated[int, Depends(cursor)]
