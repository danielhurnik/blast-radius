"""Runs the parsers in processes of their own.

This spreads the work of a large repository, and it is the only protection against a file that keeps a grammar busy:
some broken sources hold it in a single step, for minutes, where nothing inside the process can interrupt it. So every
worker has a clock that ends the whole process. The file is then kept as text without symbols, and a new worker goes on.

A worker reads files from its input and writes what it found to its output, each as a length and a pickle. It ends by
itself when its input is closed, so none is left behind when the program is killed.
"""

from __future__ import annotations

import asyncio
import faulthandler
import os
import pickle
import subprocess
import sys
from asyncio import IncompleteReadError
from asyncio.subprocess import Process
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

from blast_radius.errors import Unavailable
from blast_radius.ingest.discover import SourceFile
from blast_radius.ingest.gitsource import split_lines
from blast_radius.ingest.parsers import parse
from blast_radius.ingest.parsers.records import ParsedFile

_MOST_WORKERS = 4
_FILES_PER_WORKER = 100
"""A worker needs a third of a second to start. That is as long as it takes to parse about a hundred files."""
_SECONDS_PER_FILE = 20.0
"""A megabyte of ordinary code takes about two."""
_SIZE = 4
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

Progress = Callable[[int], Awaitable[None]]


async def parse_files(
    files: Sequence[SourceFile], progress: Progress | None = None, seconds_per_file: float = _SECONDS_PER_FILE
) -> list[ParsedFile]:
    """In the order of ``files``. ``progress`` hears now and then how many are done."""
    found: dict[int, ParsedFile] = {}
    waiting = iter(range(len(files)))
    count = min(_MOST_WORKERS, os.cpu_count() or 1, 1 + len(files) // _FILES_PER_WORKER)

    async def work(waiting: Iterator[int]) -> None:
        worker: Process | None = None
        try:
            for index in waiting:
                worker = worker or await _start(seconds_per_file)
                file = files[index]
                result = await _ask(worker, file)
                if result is None:
                    await _stop(worker)
                    worker = None
                found[index] = result or _without_symbols(file)
                if progress is not None and len(found) % _FILES_PER_WORKER == 0:
                    await progress(len(found))
        finally:
            if worker is not None:
                await _stop(worker)

    try:
        async with asyncio.TaskGroup() as workers:
            for _ in range(count):
                workers.create_task(work(waiting))
    except ExceptionGroup as group:
        raise group.exceptions[0] from None
    return [found[index] for index in range(len(files))]


async def _start(seconds_per_file: float) -> Process:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        *("-X", "utf8", "-m", __name__, str(seconds_per_file)),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=_NO_WINDOW,
    )
    try:
        assert process.stdout is not None
        await process.stdout.readexactly(1)
    except IncompleteReadError:
        # Without this, every file would look as if it had been too much for a parser.
        raise Unavailable("A process for reading source code could not be started. Run `npm run doctor`.") from None
    except BaseException:
        await _stop(process)
        raise
    return process


async def _ask(worker: Process, file: SourceFile) -> ParsedFile | None:
    """None when the worker has ended over this file."""
    assert worker.stdin is not None and worker.stdout is not None
    question = pickle.dumps((file.path, file.language, file.text.encode()))
    try:
        worker.stdin.write(len(question).to_bytes(_SIZE) + question)
        await worker.stdin.drain()
        size = int.from_bytes(await worker.stdout.readexactly(_SIZE))
        answer = pickle.loads(await worker.stdout.readexactly(size))  # noqa: S301 (written by our own process)
    except (IncompleteReadError, ConnectionError):
        return None
    assert isinstance(answer, ParsedFile)
    return answer


async def _stop(worker: Process) -> None:
    with suppress(ProcessLookupError):
        worker.kill()
    await worker.wait()


def _without_symbols(file: SourceFile) -> ParsedFile:
    empty = parse(file.path, file.language, b"\n" * len(split_lines(file.text)))
    empty.has_error = True
    return empty


def main(source: BinaryIO, target: BinaryIO, seconds_per_file: float) -> None:
    with Path(os.devnull).open("w") as nowhere:  # the clock insists on writing down where it was
        target.write(b"!")
        target.flush()
        while size := source.read(_SIZE):
            path, language, text = pickle.loads(source.read(int.from_bytes(size)))  # noqa: S301
            faulthandler.dump_traceback_later(seconds_per_file, exit=True, file=nowhere)
            answer = pickle.dumps(parse(path, language, text))
            faulthandler.cancel_dump_traceback_later()
            target.write(len(answer).to_bytes(_SIZE) + answer)
            target.flush()


if __name__ == "__main__":
    main(sys.stdin.buffer, sys.stdout.buffer, float(sys.argv[1]))
