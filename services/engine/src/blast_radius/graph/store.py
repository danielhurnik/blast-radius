"""Access to Neo4j.

``GraphReader`` is what retrieval, the critic and the API get: it opens read transactions only. ``GraphWriter`` exists
for ingest. Neo4j Community has no roles, so this split is ours to keep; a test checks who imports the writer.

Every query is a named constant from ``blast_radius.graph.queries``. Text never comes from a user or a model.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from itertools import batched
from typing import Any, LiteralString

import neo4j
from neo4j import AsyncDriver, AsyncGraphDatabase, RoutingControl
from neo4j.exceptions import AuthError, DriverError, Neo4jError, ServiceUnavailable, SessionExpired

from blast_radius.errors import Unavailable
from blast_radius.models.domain import QueryRecord
from blast_radius.tracing import QUERY_PARAMETER, span

USER = "neo4j"
_DATABASE = "neo4j"
_READ_TIMEOUT_S = 20.0

Row = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Query:
    name: str
    purpose: str
    """One sentence for the UI, which shows every query that ran."""
    cypher: str


def connect(uri: str, password: str) -> AsyncDriver:
    """Create a driver. This does no I/O; a wrong password or a stopped server shows up on first use."""
    return AsyncGraphDatabase.driver(
        uri,
        auth=(USER, password),
        user_agent="blast-radius",
        telemetry_disabled=True,
        max_connection_pool_size=16,
        connection_timeout=3.0,
        connection_acquisition_timeout=10.0,
        max_transaction_retry_time=10.0,
        notifications_min_severity="WARNING",
        # A repository without, say, any class inheritance has no REFERENCES at all. That is not a mistake.
        notifications_disabled_classifications=["UNRECOGNIZED"],
    )


async def server_version(driver: AsyncDriver) -> str | None:
    """Version of the server that answers, or None while there is none. One attempt, no retries.

    A wrong password raises ``AuthError``. Never try that again: three attempts lock the account.
    """
    try:
        async with driver.session(database=_DATABASE) as session:
            result = await session.run("CALL dbms.components() YIELD versions RETURN versions[0] AS version")
            return str((await result.single(strict=True))["version"])
    except AuthError:
        raise
    except (DriverError, Neo4jError):
        return None


async def wait_until_ready(driver: AsyncDriver, timeout_s: float) -> bool:
    """True once an authenticated query works, False when time is up. A wrong password raises at once."""
    deadline = time.monotonic() + timeout_s
    while await server_version(driver) is None:
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(0.5)
    return True


_recorder: ContextVar[list[QueryRecord] | None] = ContextVar("query_recorder", default=None)


@contextmanager
def recording() -> Iterator[list[QueryRecord]]:
    """Collect every read query made inside the block, for the "Cypher that ran" panel."""
    records: list[QueryRecord] = []
    token = _recorder.set(records)
    try:
        yield records
    finally:
        _recorder.reset(token)


def presentable(value: object) -> Any:
    """Parameters as shown to people: vectors become ``<768 floats>``, long lists are cut."""
    if isinstance(value, Mapping):
        return {str(key): presentable(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str | bytes):
        if len(value) > 32 and all(isinstance(item, float) for item in value[:32]):
            return f"<{len(value)} floats>"
        shown = [presentable(item) for item in value[:20]]
        return [*shown, f"... {len(value) - 20} more"] if len(value) > 20 else shown
    return value


class GraphReader:
    def __init__(self, driver: AsyncDriver) -> None:
        self._driver = driver

    async def read(self, query: Query, /, **params: Any) -> list[Row]:
        started = time.perf_counter()
        shown: dict[str, Any] = presentable(params)
        described = {
            "db.system.name": "neo4j",
            "db.query.summary": query.purpose,
            "db.query.text": query.cypher.strip(),
            **{f"{QUERY_PARAMETER}{name}": value for name, value in shown.items()},
        }
        with span(query.name, "cypher", **described) as traced:
            try:
                result = await self._driver.execute_query(
                    neo4j.Query(_trusted(query.cypher), timeout=_READ_TIMEOUT_S),
                    params,
                    database_=_DATABASE,
                    routing_=RoutingControl.READ,
                )
            except (ServiceUnavailable, SessionExpired) as error:
                raise Unavailable("Neo4j is not answering. Run `npm run doctor` to see why.") from error
            rows = [record.data() for record in result.records]
            traced.set_attribute("db.response.returned_rows", len(rows))
        records = _recorder.get()
        if records is not None:
            records.append(
                QueryRecord(
                    name=query.name,
                    purpose=query.purpose,
                    cypher=query.cypher.strip(),
                    params=shown,
                    rows=len(rows),
                    ms=(time.perf_counter() - started) * 1000,
                )
            )
        return rows


class GraphWriter(GraphReader):
    async def write(self, query: Query, /, **params: Any) -> list[Row]:
        result = await self._driver.execute_query(_trusted(query.cypher), params, database_=_DATABASE)
        return [record.data() for record in result.records]

    async def write_rows(self, query: Query, rows: Iterable[Mapping[str, Any]], *, batch: int, **params: Any) -> int:
        """Send ``rows`` as ``$rows`` in batches and return the sum of the ``n`` each batch reports.

        Loading queries return ``count(*) AS n``. An edge whose end point is missing is silently dropped by ``MATCH``,
        so the caller compares the sum with what it sent.
        """
        written = 0
        for group in batched(rows, batch):
            result = await self.write(query, rows=list(group), **params)
            written += int(result[0]["n"]) if result else 0
        return written

    async def autocommit(self, query: Query, /, **params: Any) -> None:
        """For schema commands and ``CALL { ... } IN TRANSACTIONS``, which refuse to run in a managed transaction."""
        async with self._driver.session(database=_DATABASE) as session:
            result = await session.run(_trusted(query.cypher), params)
            await result.consume()


def _trusted(cypher: str) -> LiteralString:
    """The driver's types ask for literal strings to discourage injection. Ours come from ``queries.py`` only."""
    return cypher
