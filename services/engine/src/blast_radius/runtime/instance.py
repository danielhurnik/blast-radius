"""One running Blast Radius per project folder.

The lock is held by the operating system, so it disappears together with the process, even after a crash or a power cut.
The record next to it only says where the running one can be found.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import BinaryIO

import psutil

from blast_radius.paths import Paths
from blast_radius.settings import LOOPBACK


@dataclass(frozen=True, slots=True)
class Instance:
    pid: int
    started: float
    """When that process was created. After a restart of the computer the same pid can belong to anything."""
    api_port: int
    bolt_port: int

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.api_port}"


def _record(paths: Paths) -> Path:
    return paths.run / "instance.json"


def running(paths: Paths) -> Instance | None:
    """The instance that runs right now, if there is one."""
    try:
        found = Instance(**json.loads(_record(paths).read_text(encoding="utf-8")))
        alive = abs(psutil.Process(found.pid).create_time() - found.started) < 1
    except (FileNotFoundError, ValueError, TypeError, psutil.Error):
        return None
    return found if alive else None


def announce(paths: Paths, *, api_port: int, bolt_port: int) -> Instance:
    """Tell the other commands where this process can be reached."""
    me = psutil.Process()
    instance = Instance(pid=me.pid, started=me.create_time(), api_port=api_port, bolt_port=bolt_port)
    draft = _record(paths).with_suffix(".tmp")
    draft.write_text(json.dumps(asdict(instance)), encoding="utf-8", newline="\n")
    draft.replace(_record(paths))
    return instance


@contextmanager
def only_instance(paths: Paths) -> Iterator[bool]:
    """Yields False when another process already holds the lock."""
    paths.run.mkdir(parents=True, exist_ok=True)
    with (paths.run / "lock").open("a+b") as file:
        if not _lock(file):
            yield False
            return
        try:
            yield True
        finally:
            _record(paths).unlink(missing_ok=True)


def _lock(file: BinaryIO) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(file.fileno(), 0, os.SEEK_SET)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True
