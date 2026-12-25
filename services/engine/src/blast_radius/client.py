"""Talks to a running Blast Radius over its public API. The command line and the demo use nothing else.

So everything they do can also be done from the page or with curl, and the demo shows the product and not a mock-up.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any, Self

import httpx
from pydantic import TypeAdapter

from blast_radius.api import autopilot
from blast_radius.errors import BlastError, Unavailable
from blast_radius.models.api import (
    CreateRunRequest,
    DemoState,
    DemoTicket,
    DemoUpdate,
    Health,
    SignoffRequest,
    SignoffResponse,
    SystemStatus,
)
from blast_radius.models.domain import (
    AuditCheck,
    AuditEntry,
    EvalReport,
    IngestRun,
    Model,
    RunDetail,
    RunSummary,
    SnapshotSummary,
)
from blast_radius.models.events import RUN_EVENT, TERMINAL_EVENTS, RunEvent

_RECONNECT_S = 0.3
_SILENCE_S = 30.0
"""The server sends a sign of life every ten seconds, so a longer silence means that the connection is dead."""


class Refused(BlastError):
    """The API said no. Code, status and sentence are the ones it sent."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class BlastClient:
    def __init__(self, url: str, *, autopilot_token: str | None = None) -> None:
        headers = {autopilot.HEADER: autopilot_token} if autopilot_token else {}
        self._http = httpx.AsyncClient(base_url=url, headers=headers, trust_env=False, timeout=60.0)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._http.aclose()

    # -- state --------------------------------------------------------------------------------------------------------

    async def health(self) -> Health:
        return Health.model_validate_json(await self._get("/api/health"))

    async def system(self) -> SystemStatus:
        return SystemStatus.model_validate_json(await self._get("/api/system"))

    async def snapshots(self) -> list[SnapshotSummary]:
        return TypeAdapter(list[SnapshotSummary]).validate_json(await self._get("/api/snapshots"))

    async def index(self, path: str, ref: str = "HEAD") -> IngestRun:
        return IngestRun.model_validate_json(await self._post("/api/snapshots", {"path": path, "ref": ref}))

    async def ingest(self, ingest_id: str) -> IngestRun:
        return IngestRun.model_validate_json(await self._get(f"/api/ingests/{ingest_id}"))

    async def remove_snapshot(self, snapshot: str) -> None:
        await self._post(f"/api/snapshots/{snapshot}/remove", {})

    # -- runs ---------------------------------------------------------------------------------------------------------

    async def start_run(self, request: CreateRunRequest) -> RunSummary:
        return RunSummary.model_validate_json(await self._post("/api/runs", request))

    async def runs(self, limit: int = 20) -> list[RunSummary]:
        return TypeAdapter(list[RunSummary]).validate_json(await self._get(f"/api/runs?limit={limit}"))

    async def run(self, run_id: str) -> RunDetail:
        return RunDetail.model_validate_json(await self._get(f"/api/runs/{run_id}"))

    async def brief(self, run_id: str) -> str:
        return (await self._get(f"/api/runs/{run_id}/brief.md")).decode("utf-8")

    async def decide(self, run_id: str, request: SignoffRequest) -> SignoffResponse:
        return SignoffResponse.model_validate_json(await self._post(f"/api/runs/{run_id}/signoff", request))

    async def cancel(self, run_id: str) -> RunSummary:
        return RunSummary.model_validate_json(await self._post(f"/api/runs/{run_id}/cancel", {}))

    async def purge(self, run_id: str) -> None:
        await self._post(f"/api/runs/{run_id}/purge", {})

    async def events(self, run_id: str, *, after: int = 0) -> AsyncGenerator[RunEvent]:
        """Every event of a run until it has ended. A lost connection, or a restarted server, goes unnoticed."""
        seen = after
        while True:
            try:
                async with self._http.stream(
                    "GET",
                    f"/api/runs/{run_id}/events",
                    headers={"last-event-id": str(seen)},
                    timeout=httpx.Timeout(10.0, read=_SILENCE_S),
                ) as reply:
                    if reply.status_code == 204:
                        return
                    if reply.status_code != 200:
                        raise _refusal(reply.status_code, await reply.aread())
                    async for line in reply.aiter_lines():
                        if line.startswith("data: "):
                            event = RUN_EVENT.validate_json(line.removeprefix("data: "))
                            seen = event.seq
                            yield event
                            if event.type in TERMINAL_EVENTS:
                                return
            except httpx.TransportError:
                pass
            await asyncio.sleep(_RECONNECT_S)

    # -- the rest -----------------------------------------------------------------------------------------------------

    async def audit(self, run_id: str | None = None) -> list[AuditEntry]:
        path = f"/api/audit?run_id={run_id}" if run_id else "/api/audit"
        return TypeAdapter(list[AuditEntry]).validate_json(await self._get(path))

    async def check_audit(self) -> AuditCheck:
        return AuditCheck.model_validate_json(await self._get("/api/audit/check"))

    async def evals(self) -> list[EvalReport]:
        return TypeAdapter(list[EvalReport]).validate_json(await self._get("/api/evals"))

    async def demo_tickets(self) -> list[DemoTicket]:
        return TypeAdapter(list[DemoTicket]).validate_json(await self._get("/api/demo/tickets"))

    async def demo(self) -> DemoState:
        return DemoState.model_validate_json(await self._get("/api/demo"))

    async def update_demo(self, news: DemoUpdate) -> DemoState:
        return DemoState.model_validate_json(await self._post("/api/demo", news))

    # -- transport ----------------------------------------------------------------------------------------------------

    async def _get(self, path: str) -> bytes:
        return await self._call("GET", path)

    async def _post(self, path: str, body: Model | dict[str, Any]) -> bytes:
        return await self._call("POST", path, body.model_dump(mode="json") if isinstance(body, Model) else body)

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> bytes:
        try:
            reply = await self._http.request(method, path, json=body)
        except httpx.TransportError as error:
            raise Unavailable("Blast Radius is not running. Start it with `npm start`.") from error
        if reply.is_error:
            raise _refusal(reply.status_code, reply.content)
        return reply.content


def _refusal(status: int, body: bytes) -> Refused:
    try:
        problem = json.loads(body)
        return Refused(status, problem["error"], problem["message"])
    except (ValueError, KeyError, TypeError):
        return Refused(status, "http_error", f"The API answered with status {status}.")
