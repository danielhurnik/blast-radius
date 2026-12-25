"""Every address the API answers to.

Function names are the operation ids in the OpenAPI document, and with that the names in the generated TypeScript
client. Handlers translate and nothing more: the work is done by the parts behind ``Services``.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path as FilePath
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import PlainTextResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent

from blast_radius.agent.brief import to_markdown
from blast_radius.api.caller import Actor, OnlyAutopilot
from blast_radius.api.demo import DemoBoard
from blast_radius.api.stream import Cursor, follow
from blast_radius.demo.tickets import stage_tickets
from blast_radius.errors import NotFound, Unavailable
from blast_radius.evals.reports import load_reports
from blast_radius.graph import queries as q
from blast_radius.ingest.gitsource import read_lines
from blast_radius.models.api import (
    AgentGraph,
    Confirm,
    CreateRunRequest,
    DemoState,
    DemoTicket,
    DemoUpdate,
    FolderChoice,
    Health,
    Neighbour,
    RegisterRepoRequest,
    RetrieveRequest,
    SignoffRequest,
    SignoffResponse,
    SourceSlice,
    SystemStatus,
)
from blast_radius.models.domain import (
    AuditCheck,
    AuditEntry,
    EvalReport,
    IngestRun,
    RetrievalResult,
    RunDetail,
    RunSummary,
    SnapshotSummary,
    Span,
)
from blast_radius.runtime.folder_dialog import ask_for_folder
from blast_radius.services import Services

router = APIRouter(prefix="/api")

_MAX_SOURCE_LINES = 400


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def _services_once_up(request: Request) -> Services:
    # Work accepted before that could be mistaken for something an earlier process has left unfinished.
    services = _services(request)
    if not services.is_up:
        raise Unavailable("Blast Radius is still starting. Try again in a moment.")
    return services


def _demo(request: Request) -> DemoBoard:
    board: DemoBoard = request.app.state.demo
    return board


App = Annotated[Services, Depends(_services)]
AppOnceUp = Annotated[Services, Depends(_services_once_up)]
Demo = Annotated[DemoBoard, Depends(_demo)]
RunId = Annotated[str, Path(max_length=64)]
SnapshotId = Annotated[str, Query(max_length=200)]


# ---------------------------------------------------------------------------------------------------------------------
# State of this instance
# ---------------------------------------------------------------------------------------------------------------------


@router.get("/health")
async def health() -> Health:
    """The process answers. Says nothing about Neo4j or the models; ``/api/system`` does."""
    return Health(pid=os.getpid())


@router.get("/system")
async def system(app: App) -> SystemStatus:
    return await app.status()


@router.get("/agent")
async def agent(app: App) -> AgentGraph:
    return app.runner.describe()


# ---------------------------------------------------------------------------------------------------------------------
# Repositories
# ---------------------------------------------------------------------------------------------------------------------


@router.get("/snapshots")
async def snapshots(app: App) -> list[SnapshotSummary]:
    return await app.snapshots.all()


@router.post("/snapshots", status_code=202)
async def index_repository(app: AppOnceUp, body: RegisterRepoRequest) -> IngestRun:
    """Index one commit of a local repository in the background. Follow it under ``/api/ingests``."""
    is_demo = FilePath(body.path) == app.paths.demo_repo
    return await app.ingest.start(body.path, body.ref, is_demo=is_demo)


@router.post("/folder")
async def choose_folder(body: Confirm) -> FolderChoice:
    """Open the window for choosing a folder on this computer, and answer when somebody has chosen one."""
    return FolderChoice(path=await ask_for_folder())


@router.post("/snapshots/{snapshot}/remove", status_code=204)
async def remove_snapshot(app: AppOnceUp, snapshot: Annotated[str, Path(max_length=200)], body: Confirm) -> None:
    """Delete an indexed commit from the graph and from the list. The repository itself is never touched."""
    await app.ingest.remove(snapshot)


@router.get("/ingests/latest")
async def latest_ingest(app: App) -> IngestRun | None:
    return await app.snapshots.latest_ingest()


@router.get("/ingests/{ingest_id}")
async def ingest(app: App, ingest_id: RunId) -> IngestRun:
    return await app.snapshots.ingest(ingest_id)


@router.get("/neighbours")
async def neighbours(
    app: App,
    snapshot: SnapshotId,
    file: Annotated[str, Query(max_length=1024)],
    symbol: Annotated[str | None, Query(max_length=512, description="Qualified name; without it, the file.")] = None,
) -> list[Neighbour]:
    """What is one step away in the code graph."""
    await app.snapshots.get(snapshot)
    node = f"{snapshot}::{file}" + (f"::{symbol}" if symbol else "")
    rows = await app.graph.read(q.NEIGHBOURS, repo=snapshot, id=node)
    return [Neighbour.model_validate(row) for row in rows]


@router.get("/source")
async def source(
    app: App,
    snapshot: SnapshotId,
    file: Annotated[str, Query(max_length=1024)],
    start: Annotated[int, Query(ge=1)] = 1,
    end: Annotated[int | None, Query(ge=1)] = None,
) -> SourceSlice:
    """Lines of an indexed file, read from the commit and not from the working folder. Secrets are masked."""
    found = await app.snapshots.get(snapshot)
    known = {row["path"]: row["language"] for row in await app.graph.read(q.FILES, repo=snapshot)}
    if file not in known:
        raise NotFound(f"{file} is not part of {snapshot}.")
    last = min(end or start + _MAX_SOURCE_LINES - 1, start + _MAX_SOURCE_LINES - 1)
    lines = await read_lines(await app.snapshots.root_path(snapshot), found.commit, file, start, last)
    return SourceSlice(
        file=file,
        start_line=start,
        end_line=start + max(len(lines), 1) - 1,
        language=known[file],
        text="\n".join(lines),
    )


@router.post("/retrieve")
async def retrieve(app: AppOnceUp, body: RetrieveRequest) -> RetrievalResult:
    """The search on its own, without the agent."""
    snapshot = await app.snapshots.get(body.snapshot)
    retriever = await app.retriever()
    return await retriever.retrieve(snapshot.id, body.ticket, body.channels)


# ---------------------------------------------------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------------------------------------------------


@router.get("/runs")
async def runs(app: App, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[RunSummary]:
    return await app.runs.recent(limit)


@router.post("/runs", status_code=202)
async def create_run(app: AppOnceUp, actor: Actor, body: CreateRunRequest) -> RunSummary:
    """Start the agent on a ticket. Follow it under ``/api/runs/{run_id}/events``."""
    await app.snapshots.get(body.snapshot)
    return await app.runner.submit(body, actor=actor)


@router.get("/runs/{run_id}")
async def run(app: App, run_id: RunId) -> RunDetail:
    return await app.runs.detail(run_id)


@router.get(
    "/runs/{run_id}/events",
    response_class=EventSourceResponse,
    responses={204: {"description": "The run has ended and there is nothing newer. Stop reconnecting."}},
)
async def run_events(request: Request, run_id: RunId, seen: Cursor) -> AsyncIterator[ServerSentEvent]:
    """The run's event log as it grows. Every message is a ``RunEvent``."""
    async with aclosing(follow(request, run_id, seen)) as events:
        async for event in events:
            yield event


@router.get("/runs/{run_id}/trace")
async def run_trace(app: App, run_id: RunId) -> list[Span]:
    await app.runs.record(run_id)
    return await app.tracing.spans(run_id)


@router.get("/runs/{run_id}/brief.md", response_class=PlainTextResponse)
async def brief_markdown(app: App, run_id: RunId) -> Response:
    record = await app.runs.record(run_id)
    if record.brief is None:
        raise NotFound("This run has no brief yet.")
    return PlainTextResponse(to_markdown(record.brief), media_type="text/markdown; charset=utf-8")


@router.post("/runs/{run_id}/signoff")
async def sign_off(app: AppOnceUp, actor: Actor, run_id: RunId, body: SignoffRequest) -> SignoffResponse:
    return await app.runner.decide(run_id, body, actor=actor)


@router.post("/runs/{run_id}/cancel")
async def cancel_run(app: AppOnceUp, actor: Actor, run_id: RunId, body: Confirm) -> RunSummary:
    return await app.runner.cancel(run_id, actor=actor)


@router.post("/runs/{run_id}/purge", status_code=204)
async def purge_run(app: AppOnceUp, actor: Actor, run_id: RunId, body: Confirm) -> None:
    """Delete a finished run with its ticket, events, checkpoints and trace. Its audit rows stay."""
    await app.runner.purge(run_id, actor=actor)


# ---------------------------------------------------------------------------------------------------------------------
# Audit log and evals
# ---------------------------------------------------------------------------------------------------------------------


@router.get("/audit")
async def audit(
    app: App,
    run_id: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[AuditEntry]:
    return await app.audit.entries(run_id=run_id, limit=limit)


@router.get("/audit/check")
async def check_audit(app: App) -> AuditCheck:
    return await app.audit.verify()


@router.get("/evals")
async def evals(app: App) -> list[EvalReport]:
    return await asyncio.to_thread(load_reports, app.paths)


# ---------------------------------------------------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------------------------------------------------


@router.get("/demo")
async def demo(board: Demo) -> DemoState:
    return board.state


@router.post("/demo", dependencies=[OnlyAutopilot])
async def update_demo(board: Demo, body: DemoUpdate) -> DemoState:
    return board.update(body)


@router.post("/demo/take-over")
async def take_over(board: Demo, body: Confirm) -> DemoState:
    """A person wants to use the page. The autopilot stops at its next step."""
    return board.take_over()


@router.get("/demo/tickets")
async def demo_tickets(app: App) -> list[DemoTicket]:
    """Tickets of the demo repository that may be shown. The rest is reserved for the evals."""
    return await asyncio.to_thread(stage_tickets, app.paths)
