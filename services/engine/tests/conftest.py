"""Shared test set-up: no test may talk to another machine, and Neo4j tests get a server of their own."""

from __future__ import annotations

import os
import socket
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
os.environ.setdefault("BLAST_ROOT", str(ROOT))

from neo4j import AsyncDriver  # noqa: E402

from blast_radius.errors import Unavailable  # noqa: E402
from blast_radius.graph.load import ensure_schema  # noqa: E402
from blast_radius.graph.store import GraphReader, GraphWriter, connect, wait_until_ready  # noqa: E402
from blast_radius.paths import Paths  # noqa: E402
from blast_radius.runtime.egress import refuse_remote_connections  # noqa: E402
from blast_radius.runtime.java import find_java  # noqa: E402
from blast_radius.runtime.neo4j_server import Neo4jServer, read_password  # noqa: E402
from blast_radius.storage.db import Database  # noqa: E402

# blast_radius.a2a does the same, but tests import the SDK before it.
os.environ["OTEL_INSTRUMENTATION_A2A_SDK_ENABLED"] = "false"

TEST_BOLT_PORT = 17790

# The same guard the product runs under. A test that tries to leave the machine fails with NonLocalAddress.
refuse_remote_connections()


@pytest.fixture
async def db(tmp_path: Path) -> AsyncIterator[Database]:
    database = await Database.open(tmp_path / "blast.db")
    yield database
    await database.close()


@dataclass(frozen=True, slots=True)
class TestServer:
    __test__ = False
    uri: str
    password: str


def _is_listening(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


@pytest.fixture(scope="session")
def neo4j_server() -> Iterator[TestServer]:
    """A Neo4j just for tests, on its own port and data folder. Reused if one is already running."""
    paths = Paths(ROOT)
    home = paths.local / "test" / "neo4j"
    uri = f"bolt://127.0.0.1:{TEST_BOLT_PORT}"
    if _is_listening(TEST_BOLT_PORT):
        password = read_password(home / "auth.env")
        assert password, f"something else is using port {TEST_BOLT_PORT}"
        yield TestServer(uri, password)
        return
    try:
        java = find_java(paths, os.environ.get("BLAST_JAVA_HOME"))
        server = Neo4jServer(home, java_home=java.home, port=TEST_BOLT_PORT, dist=paths.neo4j / "dist")
        password = server.prepare()
    except Unavailable as missing:
        pytest.skip(missing.message)
    server.start()
    try:
        deadline = time.monotonic() + 90
        while not _is_listening(TEST_BOLT_PORT):
            assert server.exit_code() is None, server.last_log_lines()
            assert time.monotonic() < deadline, "Neo4j did not open its port"
            time.sleep(0.25)
        yield TestServer(uri, password)
    finally:
        server.stop()


@pytest.fixture
async def driver(neo4j_server: TestServer) -> AsyncIterator[AsyncDriver]:
    connection = connect(neo4j_server.uri, neo4j_server.password)
    assert await wait_until_ready(connection, 60)
    yield connection
    await connection.close()


@pytest.fixture
async def writer(driver: AsyncDriver) -> GraphWriter:
    graph = GraphWriter(driver)
    await ensure_schema(graph)
    return graph


@pytest.fixture
def reader(driver: AsyncDriver, writer: GraphWriter) -> GraphReader:
    return GraphReader(driver)
