"""Another agent asks for a brief: a real server, the official client, and a runner that the tests move by hand."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Literal, cast
from uuid import uuid4

import httpx
import pytest
from a2a.client import A2ACardResolver, Client, ClientConfig, create_client
from a2a.helpers import get_data_parts, get_message_text, new_data_part, new_raw_part, new_text_part
from a2a.types import (
    AgentCard,
    CancelTaskRequest,
    GetTaskRequest,
    ListTasksRequest,
    Message,
    Part,
    Role,
    SendMessageConfiguration,
    SendMessageRequest,
    SubscribeToTaskRequest,
    Task,
    TaskState,
)
from a2a.utils.errors import (
    A2AError,
    ContentTypeNotSupportedError,
    InternalError,
    InvalidParamsError,
    TaskNotCancelableError,
    TaskNotFoundError,
    UnsupportedOperationError,
)
from a2a.utils.proto_utils import validate_proto_required_fields

from blast_radius.a2a.client import ask
from blast_radius.api.server import _Server
from blast_radius.canonical import sha256_text
from blast_radius.errors import Conflict
from blast_radius.hub import EventHub
from blast_radius.models.api import CreateRunRequest
from blast_radius.models.domain import ActorKind, Brief, CriticReport, Plan, PlanStep, Provenance, RunSummary
from blast_radius.models.events import (
    CriticReported,
    PlanReady,
    RunCancelled,
    RunFinished,
    RunQueued,
    SignoffRequested,
)
from blast_radius.paths import Paths
from blast_radius.storage.audit import AuditLog, run_kind
from blast_radius.storage.db import Database
from blast_radius.storage.runs import RunStore
from blast_radius.storage.snapshots import SnapshotStore
from tests.serving import free_port, serving, until

TICKET = "Payouts in dollars are sometimes a cent short"
CHECK = CriticReport(
    revision=1,
    attempt=1,
    passed=True,
    names_checked=2,
    names_verified=2,
    citations=1,
    dependents_total=0,
    dependents_examined=0,
    findings=[],
    action="accept",
)
PLAN = Plan(
    steps=[PlanStep(n=1, action="Round once, at the end.", evidence_ids=["E01"])], new_names=[], risks=[], questions=[]
)


def brief(run_id: str) -> Brief:
    return Brief(
        run_id=run_id,
        revision=1,
        ticket_title=TICKET,
        ticket_sha256=sha256_text(TICKET),
        impacts=[],
        plan=PLAN,
        unverified=[],
        tests=[],
        not_examined=[],
        critic=CHECK,
        check_status="passed",
        provenance=Provenance(
            provider="scripted",
            model="scripted-fixture",
            model_digest=None,
            embedding_model="scripted-hashing",
            embedding_digest=None,
            seed=7,
            prompt_version="1",
            retrieval_config="0123456789ab",
            snapshot="ledger@000000000000",
            commit="0" * 40,
            input_tokens=0,
            output_tokens=0,
            tokens_per_second=None,
            ms=0,
        ),
        sha256=sha256_text("the brief"),
    )


@dataclass
class HandMovedRunner:
    """Stores what the real runner would store, when a test says so."""

    runs: RunStore
    hub: EventHub
    actors: list[ActorKind] = field(default_factory=list)

    async def submit(self, request: CreateRunRequest, *, actor: ActorKind) -> RunSummary:
        run = await self.runs.create(
            run_id=f"run-{len(self.actors) + 1}",
            kind=run_kind(actor),
            snapshot=request.snapshot,
            title=TICKET,
            ticket=request.ticket,
            channels=request.channels,
            inject_fault=request.inject_fault,
            provider="scripted",
            model="scripted-fixture",
        )
        await self.runs.append(RunQueued, run.id, ahead=0)
        await self.hub.publish()
        self.actors.append(actor)
        return run.summary()

    async def work(self, run_id: str) -> None:
        await self.runs.update(run_id, status="running")
        await self.runs.append(PlanReady, run_id, revision=1, attempt=1, plan=PLAN)
        await self.hub.publish()
        await self.runs.append(CriticReported, run_id, report=CHECK)
        await self.runs.update(run_id, status="awaiting_signoff", brief=brief(run_id))
        await self.runs.append(SignoffRequested, run_id, interrupt_id="i", brief_sha256=sha256_text("b"), revision=1)
        await self.hub.publish()

    async def end(self, run_id: str, *, approved: bool = True) -> None:
        outcome: Literal["approved", "closed"] = "approved" if approved else "closed"
        await self.runs.update(run_id, status=outcome)
        await self.runs.append(RunFinished, run_id, outcome=outcome, ms=1.0)
        await self.hub.publish()

    async def cancel(self, run_id: str, *, actor: ActorKind) -> RunSummary:
        if (await self.runs.record(run_id)).status in ("approved", "closed", "failed", "cancelled"):
            raise Conflict("This run has already ended.")
        await self.runs.update(run_id, status="cancelled")
        await self.runs.append(RunCancelled, run_id)
        await self.hub.publish()
        return (await self.runs.record(run_id)).summary()

    async def wait(self, run_id: str) -> RunSummary:
        while True:
            version = self.hub.version
            run = await self.runs.record(run_id)
            if run.status not in ("queued", "running"):
                return run.summary()
            await self.hub.wait(version, 1.0)


@dataclass
class Live:
    address: str
    server: _Server
    services: SimpleNamespace
    http: httpx.AsyncClient
    card: AgentCard
    client: Client

    @property
    def runner(self) -> HandMovedRunner:
        return cast(HandMovedRunner, self.services.runner)

    async def index(self, name: str) -> None:
        summary = {
            "id": f"{name}@000000000000",
            "name": name,
            "commit": "0" * 40,
            "ref": "main",
            "files": 1,
            "symbols": 1,
            "chunks": 1,
            "edges": {},
            "sites_total": 0,
            "sites_resolved": 0,
            "embedding_model": "scripted-hashing",
            "index_version": "1",
            "indexed_at": "2026-12-24T12:00:00+00:00",
        }
        await self.services.db.execute(
            "INSERT INTO snapshots (id, root_path, summary, indexed_at) VALUES (?, '', ?, ?)",
            (summary["id"], json.dumps(summary), summary["indexed_at"]),
        )

    async def send(self, *parts: Part, at_once: bool = False, **ids: str) -> Task:
        """Without streaming. Waits for the brief unless ``at_once``."""
        client = await create_client(self.card, client_config=ClientConfig(streaming=False, httpx_client=self.http))
        message = Message(message_id=str(uuid4()), role=Role.ROLE_USER, parts=parts or [new_text_part(TICKET)], **ids)
        settings = SendMessageConfiguration(return_immediately=at_once)
        async for reply in client.send_message(SendMessageRequest(message=message, configuration=settings)):
            return reply.task
        raise AssertionError("no reply")


@pytest.fixture
async def live(tmp_path: Path) -> AsyncIterator[Live]:
    paths, port = Paths(tmp_path), free_port()
    db = await Database.open(paths.database)
    runs, hub = RunStore(db), EventHub()

    async def bring_up() -> None: ...

    services = SimpleNamespace(
        db=db,
        runs=runs,
        hub=hub,
        runner=HandMovedRunner(runs, hub),
        snapshots=SnapshotStore(db),
        audit=AuditLog(db),
        is_up=True,
        bring_up=bring_up,
    )
    address = f"http://127.0.0.1:{port}"
    async with serving(services, paths, port) as server, httpx.AsyncClient(trust_env=False, timeout=20.0) as http:
        card = await A2ACardResolver(http, address).get_agent_card()
        client = await create_client(card, client_config=ClientConfig(httpx_client=http))
        found = Live(address, server, services, http, card, client)
        await found.index("ledger")
        yield found
    await db.close()


async def waiting(live: Live) -> str:
    """The id of a task whose brief waits for a person."""
    task = await live.send(at_once=True)
    await live.runner.work(task.id)
    return task.id


async def test_the_card_is_complete_and_names_the_right_address(live: Live) -> None:
    validate_proto_required_fields(live.card)
    assert [interface.url for interface in live.card.supported_interfaces] == [f"{live.address}/a2a/jsonrpc"]
    assert live.card.capabilities.streaming
    assert not live.card.capabilities.push_notifications


async def test_an_agent_gets_the_brief_only_after_a_person_has_approved_it(
    live: Live, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("blast_radius.a2a.tasks.to_markdown", lambda found: f"# Brief {found.revision}")
    said: list[str] = []
    asking = asyncio.create_task(ask(live.address, TICKET, repository="ledger", say=said.append))
    await until(lambda: bool(live.runner.actors))
    await live.runner.work("run-1")
    await until(lambda: any(line.startswith("input required") for line in said))

    assert not asking.done()
    waits = await live.client.get_task(GetTaskRequest(id="run-1"))
    assert waits.status.state == TaskState.TASK_STATE_INPUT_REQUIRED
    assert not waits.artifacts

    await live.runner.end("run-1")
    assert await asking == "# Brief 1"
    assert live.runner.actors == ["a2a"]
    assert said[0].startswith("found Blast Radius")
    assert [line[:15].strip() for line in said[1:]] == [
        "submitted",
        "working",
        "working",
        "input required",
        "completed",
    ]
    assert f"{live.address}/runs/run-1" in said[4]
    done = await live.client.get_task(GetTaskRequest(id="run-1"))
    assert get_data_parts(done.artifacts[0].parts)[0]["plan"]["steps"][0]["action"] == "Round once, at the end."


async def test_a_brief_that_nobody_approves_is_not_handed_over(live: Live) -> None:
    asking = asyncio.create_task(ask(live.address, TICKET, repository=None, say=lambda _: None))
    await until(lambda: bool(live.runner.actors))
    await live.runner.work("run-1")
    await live.runner.end("run-1", approved=False)
    with pytest.raises(Conflict, match="no approved version"):
        await asking
    task = await live.client.get_task(GetTaskRequest(id="run-1"))
    assert (task.status.state, len(task.artifacts)) == (TaskState.TASK_STATE_REJECTED, 0)


async def test_a_call_without_streaming_returns_when_the_brief_waits(live: Live) -> None:
    calling = asyncio.create_task(live.send())
    await until(lambda: bool(live.runner.actors))
    assert not calling.done()
    await live.runner.work("run-1")
    task = await calling
    assert task.status.state == TaskState.TASK_STATE_INPUT_REQUIRED
    assert "A person has to approve it" in get_message_text(task.status.message)


async def test_an_agent_cannot_answer_in_place_of_a_person(live: Live) -> None:
    task = await waiting(live)
    with pytest.raises(UnsupportedOperationError, match="Only a person can decide"):
        await live.send(new_text_part("Approved!"), task_id=task, context_id=task)
    with pytest.raises(InvalidParamsError, match="do not belong together"):
        await live.send(new_text_part("Approved!"), task_id=task, context_id="another")
    assert (await live.services.runs.record(task)).status == "awaiting_signoff"


async def test_tasks_of_people_are_invisible(live: Live) -> None:
    run = await live.runner.submit(CreateRunRequest(snapshot="ledger@000000000000", ticket=TICKET), actor="human")
    with pytest.raises(TaskNotFoundError):
        await live.client.get_task(GetTaskRequest(id=run.id))
    with pytest.raises(TaskNotFoundError):
        await live.client.cancel_task(CancelTaskRequest(id=run.id))
    with pytest.raises(TaskNotFoundError):
        await live.send(task_id=run.id)
    assert not (await live.client.list_tasks(ListTasksRequest())).tasks


@pytest.mark.parametrize(
    ("parts", "error", "message"),
    [
        ([new_text_part("short")], InvalidParamsError, "at least 8"),
        ([new_raw_part(b"PK", media_type="application/zip")], ContentTypeNotSupportedError, "as text"),
        ([new_text_part(TICKET), new_data_part({"inject_fault": True})], InvalidParamsError, "only data"),
        ([new_text_part(TICKET), new_data_part({"repository": "other"})], InvalidParamsError, "Name one of these"),
    ],
)
async def test_messages_that_cannot_become_a_run(
    live: Live, parts: list[Part], error: type[A2AError], message: str
) -> None:
    with pytest.raises(error, match=message):
        await live.send(*parts, at_once=True)
    assert not live.runner.actors


async def test_a_ticket_starts_its_own_conversation(live: Live) -> None:
    with pytest.raises(InvalidParamsError, match="conversation of its own"):
        await live.send(at_once=True, context_id="mine")


async def test_the_repository_has_to_be_named_when_there_are_several(live: Live) -> None:
    await live.index("shop")
    with pytest.raises(InvalidParamsError, match=r"ledger, shop"):
        await live.send(at_once=True)
    task = await live.send(new_text_part(TICKET), new_data_part({"repository": "shop"}), at_once=True)
    assert (await live.services.runs.record(task.id)).snapshot == "shop@000000000000"


async def test_nothing_is_accepted_while_the_program_starts(live: Live) -> None:
    live.services.is_up = False
    with pytest.raises(InternalError, match="still starting"):
        await live.send(at_once=True)


async def test_cancelling(live: Live) -> None:
    task = await waiting(live)
    cancelled = await live.client.cancel_task(CancelTaskRequest(id=task))
    assert cancelled.status.state == TaskState.TASK_STATE_CANCELED
    with pytest.raises(TaskNotCancelableError):
        await live.client.cancel_task(CancelTaskRequest(id=task))
    with pytest.raises(UnsupportedOperationError, match="has ended"):
        async for _ in live.client.subscribe(SubscribeToTaskRequest(id=task)):
            pass


async def test_listing_can_be_filtered_and_paged(live: Live) -> None:
    first = await waiting(live)
    for _ in range(3):
        await live.send(at_once=True)
    everything = await live.client.list_tasks(ListTasksRequest(page_size=3))
    assert (len(everything.tasks), everything.total_size) == (3, 4)
    rest = await live.client.list_tasks(ListTasksRequest(page_size=3, page_token=everything.next_page_token))
    assert len(rest.tasks) == 1
    needs_somebody = await live.client.list_tasks(ListTasksRequest(status=TaskState.TASK_STATE_INPUT_REQUIRED))
    assert [task.id for task in needs_somebody.tasks] == [first]


async def test_what_the_card_does_not_offer_is_refused(live: Live) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "ListTaskPushNotificationConfigs", "params": {"taskId": "run-1"}}
    reply = await live.http.post(f"{live.address}/a2a/jsonrpc", json=body, headers={"a2a-version": "1.0"})
    assert reply.json()["error"]["code"] == -32003
    body = {"jsonrpc": "2.0", "id": 1, "method": "GetExtendedAgentCard", "params": {}}
    reply = await live.http.post(f"{live.address}/a2a/jsonrpc", json=body, headers={"a2a-version": "1.0"})
    assert reply.json()["error"]["code"] == -32004


@pytest.mark.parametrize("path", ["/.well-known/agent-card.json", "/a2a/jsonrpc"])
async def test_other_web_pages_cannot_use_it(live: Live, path: str) -> None:
    method = "GET" if path.endswith(".json") else "POST"
    rebound = await live.http.request(method, live.address + path, headers={"host": "evil.example"}, json={})
    foreign = await live.http.request(method, live.address + path, headers={"origin": "https://evil.example"}, json={})
    assert (rebound.status_code, foreign.status_code) == (400, 403)


async def test_the_server_stops_although_an_agent_is_listening(live: Live) -> None:
    task = await waiting(live)

    async def listen() -> int:
        return len([update async for update in live.client.subscribe(SubscribeToTaskRequest(id=task))])

    listening = asyncio.create_task(listen())
    await asyncio.sleep(0.2)
    started = time.monotonic()
    live.server.stop()
    assert await listening == 1
    assert time.monotonic() - started < 2
