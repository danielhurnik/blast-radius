"""One SQLite file behind one async connection.

Reads run whenever they like. Writes go through a lock, because statements of two coroutines on the same connection
would otherwise end up in each other's transaction.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Protocol, Self

import aiosqlite

from blast_radius.storage.schema import MIGRATIONS

Params = Sequence[object]

PRAGMAS = (
    "journal_mode=WAL",
    "synchronous=NORMAL",
    "foreign_keys=ON",
    "busy_timeout=5000",
    # Otherwise the text of a deleted run stays readable in the file until something else needs the space.
    "secure_delete=ON",
)


class Executor(Protocol):
    """What the stores need. Both ``Database`` and ``Transaction`` provide it."""

    async def execute(self, sql: str, params: Params = ()) -> int: ...
    async def fetch_one(self, sql: str, params: Params = ()) -> aiosqlite.Row | None: ...
    async def fetch_all(self, sql: str, params: Params = ()) -> list[aiosqlite.Row]: ...


class Transaction:
    """Statements inside one open write transaction."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    async def execute(self, sql: str, params: Params = ()) -> int:
        """Run one statement and return the number of rows it changed."""
        async with self._conn.execute(sql, params) as cursor:
            return cursor.rowcount

    async def executemany(self, sql: str, rows: Sequence[Params]) -> None:
        async with self._conn.executemany(sql, rows):
            pass

    async def fetch_one(self, sql: str, params: Params = ()) -> aiosqlite.Row | None:
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def fetch_all(self, sql: str, params: Params = ()) -> list[aiosqlite.Row]:
        async with self._conn.execute(sql, params) as cursor:
            return list(await cursor.fetchall())


class Database:
    def __init__(self, conn: aiosqlite.Connection, path: Path) -> None:
        self._conn = conn
        self._path = path
        self._reader = Transaction(conn)
        self._write_lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: Path, migrations: Sequence[str] = MIGRATIONS) -> Self:
        path.parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None: the driver never opens a transaction behind our back.
        conn = await aiosqlite.connect(path, isolation_level=None)
        try:
            conn.row_factory = aiosqlite.Row
            for pragma in PRAGMAS:
                await conn.execute(f"PRAGMA {pragma}")
            db = cls(conn, path)
            await db._migrate(migrations)
        except BaseException:
            # The connection has its own thread, and Python does not exit while that thread is waiting for work.
            await conn.close()
            raise
        return db

    async def close(self) -> None:
        await self._conn.close()

    async def execute(self, sql: str, params: Params = ()) -> int:
        async with self._write_lock:
            return await self._reader.execute(sql, params)

    async def fetch_one(self, sql: str, params: Params = ()) -> aiosqlite.Row | None:
        return await self._reader.fetch_one(sql, params)

    async def fetch_all(self, sql: str, params: Params = ()) -> list[aiosqlite.Row]:
        return await self._reader.fetch_all(sql, params)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Transaction]:
        """All or nothing. Do not call ``Database.execute`` inside: it would wait for this block to end."""
        async with self._write_lock:
            try:
                await self._conn.execute("BEGIN IMMEDIATE")
                yield Transaction(self._conn)
            except BaseException:
                # Also reached when the task is cancelled while BEGIN is still running in the worker thread; the
                # rollback is queued behind it. If BEGIN itself failed there is nothing to roll back.
                with suppress(sqlite3.OperationalError):
                    await self._conn.execute("ROLLBACK")
                raise
            await self._conn.execute("COMMIT")

    async def forget_deleted(self) -> None:
        """Empty the write-ahead log. Until then, what was deleted can still be read in it.

        This needs a connection that is not in the middle of a read, and on ours somebody may be.
        """
        async with aiosqlite.connect(self._path) as conn:
            await conn.execute("PRAGMA busy_timeout=5000")
            await conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    async def _migrate(self, migrations: Sequence[str]) -> None:
        row = await self.fetch_one("PRAGMA user_version")
        current = int(row[0]) if row else 0
        if current > len(migrations):
            raise RuntimeError(
                f"The database was written by a newer version (schema {current}, this code knows {len(migrations)})."
            )
        for number, script in enumerate(migrations[current:], start=current + 1):
            await self._conn.executescript(f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version={number};\nCOMMIT;")
