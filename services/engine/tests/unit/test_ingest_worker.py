from __future__ import annotations

import asyncio
import subprocess
import sys

import psutil
import pytest

from blast_radius.ingest.discover import SourceFile
from blast_radius.ingest.filenames import language
from blast_radius.ingest.parsers import parse
from blast_radius.ingest.worker import parse_files


def file(path: str, text: str) -> SourceFile:
    return SourceFile(path, "b" * 40, language(path), False, text, 0)


def workers() -> list[psutil.Process]:
    return [child for child in psutil.Process().children(recursive=True) if "python" in child.name().lower()]


async def test_files_come_back_in_their_order_and_as_the_parser_leaves_them() -> None:
    files = [file(f"m{n}.py", f"def f{n}():\n    return {n}\n") for n in range(250)]
    heard: list[int] = []

    async def hear(done: int) -> None:
        heard.append(done)

    found = await parse_files(files, hear)
    assert found == [parse(each.path, each.language, each.text.encode()) for each in files]
    assert heard == [100, 200]
    assert workers() == []


async def test_a_file_that_takes_too_long_loses_its_symbols_and_nothing_else() -> None:
    slow = file("slow.py", "def f():\n    return g(1, 2, 3)\n" * 30_000)
    before, stuck, after = await parse_files(
        [file("a.py", "def a(): ...\n"), slow, file("b.py", "def b(): ...\n")], seconds_per_file=0.5
    )
    assert [symbol.name for symbol in before.symbols + after.symbols] == ["a", "a", "b", "b"]
    assert (stuck.has_error, stuck.loc, len(stuck.symbols)) == (True, 60_000, 1)


async def test_no_worker_is_left_when_the_work_is_cancelled() -> None:
    slow = file("slow.py", "def f():\n    return g(1, 2, 3)\n" * 30_000)
    task = asyncio.create_task(parse_files([slow] * 50))
    async with asyncio.timeout(20):
        while not workers():  # noqa: ASYNC110 (nobody tells when a process appears)
            await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert workers() == []


def test_a_worker_ends_when_nobody_is_there_to_ask() -> None:
    done = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "blast_radius.ingest.worker", "20"],
        input=b"",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert (done.returncode, done.stdout) == (0, b"!")
