"""The demo repository: made from the files in ``fixtures/ledger``, then indexed like any other repository."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from blast_radius.client import BlastClient
from blast_radius.errors import IngestFailed, Unavailable
from blast_radius.paths import Paths

BASE = "c008"
"""The last commit before the first ticket was solved. In later ones the answers are already in the code."""

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


async def index_demo_repository(client: BlastClient, paths: Paths) -> str:
    """Returns the snapshot. Takes a moment the first time and no time after that."""
    await asyncio.to_thread(build_ledger, paths, paths.demo_repo, "--at", BASE)
    ingest = await client.index(str(paths.demo_repo))
    while ingest.status in ("pending", "running"):
        await asyncio.sleep(0.3)
        ingest = await client.ingest(ingest.id)
    if ingest.status == "failed":
        raise IngestFailed(f"The demo repository could not be indexed: {ingest.error}")
    return ingest.snapshot


def build_ledger(paths: Paths, destination: Path, *options: str) -> None:
    """The same files always give the same commits, so building it again changes nothing."""
    done = subprocess.run(
        [sys.executable, "-X", "utf8", str(paths.fixture / "build.py"), "build", str(destination), *options],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=120,
        creationflags=_NO_WINDOW,
    )
    if done.returncode != 0:
        raise Unavailable(f"The demo repository could not be built: {done.stderr.strip()[-500:]}")
