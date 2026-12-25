from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from blast_radius.canonical import sha256_text
from blast_radius.errors import NotFound
from blast_radius.models.events import RunQueued, RunStarted, StepStarted
from blast_radius.storage.audit import GENESIS, AuditLog, run_kind
from blast_radius.storage.db import Database
from blast_radius.storage.embeddings import EmbeddingCache, cache_key, pack, unpack
from blast_radius.storage.runs import RecordedDecision, RunRecord, RunStore


async def make_run(
    store: RunStore, run_id: str = "r1", *, ticket: str = "Součet faktury je o haléř jinak."
) -> RunRecord:
    return await store.create(
        run_id=run_id,
        kind="interactive",
        snapshot="demo@000000000001",
        title="Zaokrouhlení → haléře",
        ticket=ticket,
        channels=["lexical", "graph"],
        inject_fault=False,
        provider="scripted",
        model="scripted-fixture",
    )


async def test_a_run_survives_the_round_trip(db: Database) -> None:
    store = RunStore(db)
    created = await make_run(store)
    assert created.status == "queued"
    assert created.channels == ["lexical", "graph"]
    assert not created.cancel_asked
    decision = RecordedDecision(interrupt_id="i1", decision="bounce", feedback="Česky, prosím")
    await store.update("r1", status="awaiting_signoff", revision=2, decision=decision)
    record = await store.record("r1")
    assert (record.status, record.revision, record.decision) == ("awaiting_signoff", 2, decision)
    assert record.title == "Zaokrouhlení → haléře"
    await store.update("r1", decision=None, cancel_asked=True)
    record = await store.record("r1")
    assert record.decision is None
    assert record.cancel_asked is True
    with pytest.raises(NotFound):
        await store.update("nobody", status="failed")


async def test_events_are_numbered_per_run_and_replay_from_any_point(db: Database) -> None:
    store = RunStore(db)
    await make_run(store, "r1")
    await make_run(store, "r2")
    await store.append(RunQueued, "r1", ahead=1)
    await store.append(RunQueued, "r2", ahead=0)
    second = await store.append(StepStarted, "r1", step="retrieve", revision=1, attempt=1)
    assert second.seq == 2
    assert [event.seq for event in await store.events("r1")] == [1, 2]
    assert [event.type for event in await store.events("r1", after=1)] == ["step.started"]
    assert (await store.detail("r1")).last_seq == 2
    with pytest.raises(ValueError, match="Field required"):
        await store.append(RunStarted, "r1", kind="demo")


async def test_a_failed_transaction_leaves_nothing_behind(db: Database) -> None:
    store = RunStore(db)
    await make_run(store)
    with pytest.raises(RuntimeError, match="half way"):
        async with db.transaction() as tx:
            await store.update("r1", status="approved", on=tx)
            await store.append(RunQueued, "r1", on=tx, ahead=0)
            raise RuntimeError("half way")
    assert (await store.record("r1")).status == "queued"
    assert await store.events("r1") == []


async def test_a_cancelled_transaction_rolls_back_and_frees_the_lock(db: Database) -> None:
    store = RunStore(db)
    await make_run(store)
    inside = asyncio.Event()

    async def writer() -> None:
        async with db.transaction() as tx:
            await store.update("r1", status="approved", on=tx)
            inside.set()
            await asyncio.sleep(30)

    task = asyncio.create_task(writer())
    await inside.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await store.record("r1")).status == "queued"
    await asyncio.wait_for(store.update("r1", status="running"), 2)


async def test_many_writers_do_not_mix_their_transactions(db: Database) -> None:
    store = RunStore(db)
    await make_run(store)

    async def one(number: int) -> None:
        async with db.transaction() as tx:
            await store.append(RunQueued, "r1", on=tx, ahead=number)
            await asyncio.sleep(0)
            if number % 3 == 0:
                raise RuntimeError

    results = await asyncio.gather(*(one(i) for i in range(30)), return_exceptions=True)
    assert sum(isinstance(result, RuntimeError) for result in results) == 10
    events = await store.events("r1")
    assert [event.seq for event in events] == list(range(1, 21))


async def test_the_audit_chain_notices_every_kind_of_edit(db: Database, tmp_path: Path) -> None:
    store, log = RunStore(db), AuditLog(db)
    run = await make_run(store)
    for name in ("Eva", "Honza", "Jiří"):
        async with db.transaction() as tx:
            await log.append(tx, run=run, event="signoff.bounce", actor_kind="human", claimed_name=name)
    check = await log.verify()
    assert (check.intact, check.rows, check.broken_at) == (True, 3, None)
    entries = await log.entries(run_id="r1")
    assert [entry.claimed_name for entry in entries] == ["Jiří", "Honza", "Eva"]
    assert entries[-1].prev_hash == GENESIS
    assert check.head == entries[0].hash

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        await db.execute("UPDATE audit SET entry = '{}' WHERE seq = 2")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        await db.execute("DELETE FROM audit")

    # Someone with the file can drop the triggers. The chain still shows it, whatever they change.
    await db.execute("DROP TRIGGER audit_no_update")
    await db.execute("DROP TRIGGER audit_no_delete")
    row = await db.fetch_one("SELECT entry, hash FROM audit WHERE seq = 2")
    assert row is not None
    original, original_hash = row["entry"], row["hash"]

    changed = json.dumps(json.loads(original) | {"claimed_name": "Mallory"})
    await db.execute("UPDATE audit SET entry = ? WHERE seq = 2", (changed,))
    assert (await log.verify()).broken_at == 2

    forged = json.loads(changed)
    forged["hash"] = sha256_text("forged")
    await db.execute("UPDATE audit SET entry = ?, hash = ? WHERE seq = 2", (json.dumps(forged), forged["hash"]))
    assert (await log.verify()).broken_at == 2

    await db.execute("UPDATE audit SET entry = ?, hash = ? WHERE seq = 2", (original, original_hash))
    assert (await log.verify()).intact
    await db.execute("DELETE FROM audit WHERE seq = 2")
    assert (await log.verify()).broken_at == 2


def test_the_kind_of_a_run_follows_from_who_started_it() -> None:
    assert run_kind("human") == "interactive"
    assert run_kind("autopilot") == "demo"
    with pytest.raises(KeyError):
        run_kind("system")


async def test_embedding_cache_keeps_single_precision(db: Database) -> None:
    cache = EmbeddingCache(db)
    keys = [cache_key("digest", "search_document: ", f"text {i}") for i in range(1200)]
    await cache.put_many({key: [i, 0.1, -0.25] for i, key in enumerate(keys)})
    found = await cache.get_many([*keys, "missing"])
    assert len(found) == 1200
    assert found[keys[7]].tolist() == pytest.approx([7, 0.1, -0.25])
    assert unpack(pack([0.1])) == unpack(pack(unpack(pack([0.1]))))
    assert cache_key("a", "search_query: ", "x") != cache_key("a", "search_document: ", "x")


async def test_nothing_of_a_deleted_run_is_left_in_the_file(tmp_path: Path) -> None:
    file = tmp_path / "blast.db"
    db = await Database.open(file)
    await make_run(RunStore(db), ticket="The word is xylophone. " * 400)
    await db.close()
    assert b"xylophone" in file.read_bytes()

    db = await Database.open(file)
    await db.execute("DELETE FROM runs")
    await db.close()
    assert b"xylophone" not in file.read_bytes()


async def test_reopening_keeps_the_data_and_a_newer_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "data" / "blast.db"
    first = await Database.open(path)
    await make_run(RunStore(first))
    await first.close()
    second = await Database.open(path)
    assert (await RunStore(second).record("r1")).id == "r1"
    await second.execute("PRAGMA user_version = 99")
    await second.close()
    with pytest.raises(RuntimeError, match="newer version"):
        await Database.open(path)


def test_a_refused_file_ends_the_process_instead_of_hanging_it(tmp_path: Path) -> None:
    path = tmp_path / "blast.db"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 99")
    conn.close()
    script = (
        "import asyncio, pathlib, sys; from blast_radius.storage.db import Database;"
        "asyncio.run(Database.open(pathlib.Path(sys.argv[1])))"
    )
    done = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script, str(path)],
        capture_output=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    assert done.returncode == 1
    assert "written by a newer version" in done.stderr
