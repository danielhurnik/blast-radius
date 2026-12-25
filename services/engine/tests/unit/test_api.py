"""The API without Neo4j or models: who gets in, how errors look, and how a run's events are streamed."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from blast_radius.api.app import create_app
from blast_radius.api.autopilot import HEADER as AUTOPILOT_HEADER
from blast_radius.api.export import document
from blast_radius.api.guard import MAX_BODY
from blast_radius.errors import Unavailable
from blast_radius.hub import EventHub
from blast_radius.models.api import CreateRunRequest
from blast_radius.models.domain import ActorKind, RunSummary
from blast_radius.models.events import RUN_EVENT, RunEvent, RunFailed, RunFinished, RunQueued, StepStarted
from blast_radius.paths import Paths
from blast_radius.services import Services
from blast_radius.settings import Settings
from blast_radius.storage.audit import AuditLog, run_kind
from blast_radius.storage.db import Database
from blast_radius.storage.runs import RunStore
from blast_radius.storage.snapshots import SnapshotStore

HOME = "http://127.0.0.1:8787"
TOKEN = "the-token-of-this-demo"
FROM_PAGE = {"origin": HOME, "sec-fetch-site": "same-origin"}
TICKET = {"snapshot": "ledger@000000000000", "ticket": "Payouts are a cent short"}


class FakeRunner:
    """Remembers who asked for what."""

    def __init__(self, runs: RunStore) -> None:
        self.actors: list[ActorKind] = []
        self._runs = runs

    async def submit(self, request: CreateRunRequest, *, actor: ActorKind) -> RunSummary:
        self.actors.append(actor)
        record = await new_run(self._runs, f"run-{len(self.actors)}", actor)
        return record


async def new_run(runs: RunStore, run_id: str, actor: ActorKind = "human") -> RunSummary:
    record = await runs.create(
        run_id=run_id,
        kind=run_kind(actor),
        snapshot="ledger@000000000000",
        title="Payouts are a cent short",
        ticket="Payouts are a cent short",
        channels=["lexical"],
        inject_fault=False,
        provider="scripted",
        model="scripted-fixture",
    )
    return record.summary()


class Fakes(SimpleNamespace):
    is_up = True
    runs: RunStore
    hub: EventHub
    runner: FakeRunner

    async def bring_up(self) -> None: ...

    async def retriever(self) -> None:
        raise Unavailable("Ollama is not running.")

    async def status(self) -> None:
        raise RuntimeError("secret text from a file")


@pytest.fixture
def opened() -> dict[str, Any]:
    return {}


@pytest.fixture
def client(tmp_path: Path, opened: dict[str, Any]) -> Iterator[TestClient]:
    paths = Paths(tmp_path)

    @asynccontextmanager
    async def fakes() -> AsyncIterator[Services]:
        db = await Database.open(paths.database)
        runs, hub = RunStore(db), EventHub()
        snapshots = SnapshotStore(db)
        await db.execute(
            "INSERT INTO snapshots (id, root_path, summary, indexed_at) VALUES (?, '', ?, '')",
            ("ledger@000000000000", json.dumps(SNAPSHOT)),
        )
        opened["services"] = Fakes(
            runs=runs, hub=hub, runner=FakeRunner(runs), snapshots=snapshots, audit=AuditLog(db), paths=paths
        )
        try:
            yield cast(Services, opened["services"])
        finally:
            await db.close()

    app = create_app(fakes, settings=Settings(), paths=paths, autopilot_token=TOKEN)
    with TestClient(app, base_url=HOME, raise_server_exceptions=False) as found:
        yield found


SNAPSHOT = {
    "id": "ledger@000000000000",
    "name": "ledger",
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


# -- the guard --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1:8787", "localhost:8787", "[::1]:8787", "127.0.0.1"])
def test_own_names_are_answered(client: TestClient, host: str) -> None:
    assert client.get("/api/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize(
    "host", ["evil.example", "127.0.0.1.evil.example", "localhost.evil.example:8787", "", "[", "0"]
)
def test_dns_rebinding_is_refused(client: TestClient, host: str) -> None:
    """The attacker's page has resolved its own name to 127.0.0.1, so only the Host header gives it away."""
    for path in ("/api/runs", "/", "/runs/abc"):
        reply = client.get(path, headers={"host": host})
        assert (reply.status_code, reply.json()["error"]) == (400, "foreign_host")


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"origin": "http://127.0.0.1:9999"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
        {"sec-fetch-site": "cross-site", "sec-fetch-mode": "no-cors"},
    ],
)
def test_other_pages_can_neither_read_nor_write(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/api/runs", headers=headers).status_code == 403
    reply = client.post("/api/runs", json=TICKET, headers=headers)
    assert (reply.status_code, reply.json()["error"]) == (403, "foreign_origin")


def test_typing_an_api_address_works_but_only_for_reading(client: TestClient) -> None:
    typed = {"sec-fetch-site": "none"}
    assert client.get("/api/runs", headers=typed).status_code == 200
    assert client.post("/api/runs", json=TICKET, headers=typed).status_code == 403


def test_links_to_the_page_from_elsewhere_work(client: TestClient) -> None:
    reply = client.get("/runs/abc", headers={"sec-fetch-site": "cross-site", "accept": "text/html"})
    assert reply.status_code == 503, "the page is not built in this test, but the request got through"
    assert "npm run setup" in reply.text


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", ""])
def test_a_form_cannot_change_anything(client: TestClient, content_type: str) -> None:
    reply = client.post("/api/runs", content=json.dumps(TICKET), headers={"content-type": content_type})
    assert (reply.status_code, reply.json()["error"]) == (415, "json_only")


def test_large_and_unmeasured_bodies_are_refused(client: TestClient) -> None:
    assert client.post("/api/runs", json={"ticket": "x" * MAX_BODY}).status_code == 413

    def chunks() -> Iterator[bytes]:
        yield b"{}"

    reply = client.post("/api/runs", content=chunks(), headers={"content-type": "application/json"})
    assert reply.status_code == 411


def test_every_answer_carries_the_security_headers(client: TestClient) -> None:
    for reply in (
        client.get("/api/health"),
        client.get("/"),
        client.get("/api/nothing"),
        client.get("/api/health", headers={"host": "evil.example"}),
    ):
        assert reply.headers["content-security-policy"].startswith("default-src 'none'; script-src 'self';")
        assert reply.headers["x-content-type-options"] == "nosniff"
        assert "access-control-allow-origin" not in reply.headers
    assert client.get("/api/health").headers["cache-control"] == "no-store"
    assert client.options("/api/runs", headers={"origin": "https://evil.example"}).status_code == 403


# -- who did it -------------------------------------------------------------------------------------------------------


def test_the_server_works_out_who_acts(client: TestClient, opened: dict[str, Any]) -> None:
    kinds = [
        client.post("/api/runs", json=TICKET, headers=headers).json()["kind"]
        for headers in (FROM_PAGE, {}, {AUTOPILOT_HEADER: TOKEN}, {**FROM_PAGE, AUTOPILOT_HEADER: TOKEN})
    ]
    assert kinds == ["interactive", "cli", "demo", "demo"]
    assert opened["services"].runner.actors == ["human", "cli", "autopilot", "autopilot"]


def test_a_wrong_autopilot_token_is_an_error_and_not_a_downgrade(client: TestClient) -> None:
    reply = client.post("/api/runs", json=TICKET, headers={AUTOPILOT_HEADER: "guess"})
    assert (reply.status_code, reply.json()["error"]) == (403, "not_the_autopilot")


def test_only_the_autopilot_moves_the_demo_and_anyone_can_stop_it(client: TestClient) -> None:
    beat = {"beat": "map", "caption": "Three files call it.", "run_id": "run-1"}
    assert client.post("/api/demo", json=beat, headers=FROM_PAGE).status_code == 403
    state = client.post("/api/demo", json=beat, headers={AUTOPILOT_HEADER: TOKEN}).json()
    assert state["active"] and state["beat"] == "map"

    assert client.post("/api/demo/take-over", json={}, headers=FROM_PAGE).json()["taken_over"]
    state = client.post("/api/demo", json=beat, headers={AUTOPILOT_HEADER: TOKEN}).json()
    assert state["taken_over"] and not state["active"], "the runner learns about it from the answer"


# -- errors -----------------------------------------------------------------------------------------------------------


def test_errors_always_have_the_same_shape(client: TestClient) -> None:
    short = client.post("/api/runs", json={"snapshot": "x", "ticket": "hi"})
    assert short.status_code == 422
    assert short.json() == {"error": "invalid", "message": "ticket: String should have at least 8 characters"}
    assert client.get("/api/runs/none").json() == {"error": "not_found", "message": "There is no run none."}
    assert client.get("/api/typo").json() == {"error": "not_found", "message": "There is nothing at /api/typo."}
    unindexed = client.post("/api/runs", json={**TICKET, "snapshot": "other@1"})
    assert (unindexed.status_code, unindexed.json()["message"]) == (404, "other@1 is not indexed.")
    waiting = client.post("/api/retrieve", json=TICKET)
    assert (waiting.status_code, waiting.json()["error"]) == (503, "unavailable")


def test_a_bug_does_not_leak_its_message(client: TestClient) -> None:
    reply = client.get("/api/system")
    assert (reply.status_code, reply.json()["error"]) == (500, "internal")
    assert "secret text" not in reply.text
    assert "RuntimeError" in reply.text


# -- the event stream -------------------------------------------------------------------------------------------------


def messages(lines: Iterator[str]) -> Iterator[tuple[int, RunEvent]]:
    fields: dict[str, str] = {}
    for line in lines:
        name, _, value = line.partition(": ")
        if name:
            fields[name] = value
        elif "data" in fields:  # an empty line ends a message; one without data is a comment or a retry hint
            assert "event" not in fields, "a browser drops named messages it has no listener for"
            yield int(fields["id"]), RUN_EVENT.validate_json(fields["data"])
            fields = {}


async def a_run_with(services: Any, *events: tuple[Any, dict[str, Any]], status: Any = "running") -> None:
    await new_run(services.runs, "r")
    for kind, fields in events:
        await services.runs.append(kind, "r", **fields)
    await services.runs.update("r", status=status)


QUEUED = (RunQueued, {"ahead": 0})
RETRIEVE = (StepStarted, {"step": "retrieve", "revision": 1, "attempt": 1})
ENDED = (RunFinished, {"outcome": "approved", "ms": 12.0})


def test_a_finished_run_replays_from_where_the_client_stopped(client: TestClient, opened: dict[str, Any]) -> None:
    assert client.portal is not None
    client.portal.call(lambda: a_run_with(opened["services"], QUEUED, RETRIEVE, ENDED, status="approved"))

    with client.stream("GET", "/api/runs/r/events") as reply:
        assert reply.headers["content-type"].startswith("text/event-stream")
        assert [(n, e.type) for n, e in messages(reply.iter_lines())] == [
            (1, "run.queued"),
            (2, "step.started"),
            (3, "run.finished"),
        ]
    with client.stream("GET", "/api/runs/r/events", headers={"last-event-id": "2"}) as reply:
        assert [n for n, _ in messages(reply.iter_lines())] == [3]
    with client.stream("GET", "/api/runs/r/events?after=1") as reply:
        assert [n for n, _ in messages(reply.iter_lines())] == [2, 3]
    done = client.get("/api/runs/r/events", headers={"last-event-id": "3"})
    assert (done.status_code, done.content) == (204, b"")
    assert client.get("/api/runs/nobody/events").status_code == 404
    assert client.get("/api/runs/r/events", headers={"last-event-id": "abc"}).status_code == 422


def test_a_live_run_is_followed_until_it_ends(client: TestClient, opened: dict[str, Any]) -> None:
    services = opened["services"]
    assert client.portal is not None
    # Everything was seen already, but a run that waits for a decision is not over: no 204 here.
    client.portal.call(lambda: a_run_with(services, QUEUED, status="awaiting_signoff"))

    async def later() -> None:
        for kind, fields in (RETRIEVE, (RunFailed, {"step": "retrieve", "error": "Neo4j went away"})):
            await asyncio.sleep(0.05)
            await services.runs.append(kind, "r", **fields)
            await services.hub.publish()

    client.portal.start_task_soon(later)
    with client.stream("GET", "/api/runs/r/events", headers={"last-event-id": "1"}) as reply:
        assert [(n, e.type) for n, e in messages(reply.iter_lines())] == [(2, "step.started"), (3, "run.failed")]
    assert cast(Any, client.app).state.streams == 0


def test_streams_end_when_the_server_stops(client: TestClient, opened: dict[str, Any]) -> None:
    services = opened["services"]
    assert client.portal is not None
    client.portal.call(lambda: a_run_with(services, QUEUED))
    with client.stream("GET", "/api/runs/r/events") as reply:
        stream = messages(reply.iter_lines())
        assert next(stream)[0] == 1
        client.portal.call(services.hub.close)
        assert list(stream) == []


# -- the contract -----------------------------------------------------------------------------------------------------


def test_the_exported_document_describes_the_events() -> None:
    api = json.loads(document())
    schemas = api["components"]["schemas"]
    assert schemas["RunEvent"]["discriminator"]["propertyName"] == "type"
    assert set(schemas["RunEvent"]["discriminator"]["mapping"]) >= {"run.failed", "run.cancelled", "llm.delta"}
    names = [operation["operationId"] for path in api["paths"].values() for operation in path.values()]
    assert len(names) == len(set(names))
    assert {"create_run", "run_events", "sign_off"} <= set(names)
    assert "Problem" in schemas
