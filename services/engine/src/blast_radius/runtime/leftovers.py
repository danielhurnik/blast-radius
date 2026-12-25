"""Finds and ends processes of this project folder that nobody looks after any more.

The job object normally makes this unnecessary. It is here for the day it did not work, and for ``npm run stop``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

import psutil

from blast_radius.paths import Paths

_PRODUCT_COMMANDS = {"demo", "up", "serve"}


def ours(paths: Paths) -> list[psutil.Process]:
    """Neo4j servers and Blast Radius processes that belong to this folder, except the one that asks."""
    me = psutil.Process()
    family = {me.pid, *(parent.pid for parent in me.parents())}
    return [process for process in _candidates(paths) if process.pid not in family]


def _candidates(paths: Paths) -> Iterator[psutil.Process]:
    for process in psutil.process_iter():
        # A process that has ended, or that belongs to another user, is none of our business.
        with suppress(psutil.Error):
            name = process.name().lower()
            if (name.startswith("java") and _is_our_neo4j(process, paths)) or (
                name.startswith("python") and _is_our_python(process, paths)
            ):
                yield process


def _is_our_neo4j(process: psutil.Process, paths: Paths) -> bool:
    return "org.neo4j.server.CommunityEntryPoint" in process.cmdline() and _is_inside(process.cwd(), paths.neo4j)


def _is_our_python(process: psutil.Process, paths: Paths) -> bool:
    """``.local/venv/.../python -X utf8 -m blast_radius demo``, but not a test run or an eval."""
    command = process.cmdline()
    if "blast_radius" not in command or not _is_inside(command[0], paths.local):
        return False
    return bool(_PRODUCT_COMMANDS.intersection(command[command.index("blast_radius") + 1 :][:1]))


def _is_inside(path: str, folder: Path) -> bool:
    return Path(path).resolve().is_relative_to(folder.resolve())


def end(processes: list[psutil.Process]) -> None:
    """End them and everything they have started. When this returns, their ports and files are free again."""
    family = processes + [child for process in processes for child in _children(process)]
    for process in family:  # parents first, so that none of them starts a replacement
        with suppress(psutil.NoSuchProcess):
            process.kill()
    psutil.wait_procs(family, timeout=10)


def _children(process: psutil.Process) -> list[psutil.Process]:
    with suppress(psutil.NoSuchProcess):
        return list(process.children(recursive=True))
    return []
