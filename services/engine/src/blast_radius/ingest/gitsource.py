"""Reads commits of a local repository through ``git``, without trusting anything in it.

A repository can come from anyone, and its own configuration may name programs for git to run. This is the only module
that starts git, and every call goes through ``_run``: commands that only read objects, no shell, and an environment
that turns off hooks, monitors, prompts and every way to fetch. Nothing is checked out and the working folder is never
read, so a snapshot is always a commit.

What this cannot stop: git reads ``.git/config`` before anything else, and a folder prepared by hand can make it open
files elsewhere, even on a network share (``include.path``). Cloning never copies such settings.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from collections import Counter
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from itertools import batched
from pathlib import Path, PureWindowsPath
from typing import Self

import psutil

from blast_radius.errors import IngestFailed, Invalid, NotFound, Unavailable
from blast_radius.ingest.filenames import holds_secrets, language
from blast_radius.ingest.scrub import scrub

_TIMEOUT_S = 60.0
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_HASH = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

_SWITCHES = [
    *("-c", "core.fsmonitor=false"),
    *("-c", f"core.hooksPath={os.devnull}"),
    *("-c", "protocol.allow=never"),
    *("-c", "credential.helper="),
    *("-c", "core.quotePath=false"),
]
_ENVIRONMENT = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_OPTIONAL_LOCKS": "0",
    # The switch above is not enough. A repository can allow itself `ext::`, which runs any program as soon as an
    # object is missing and git goes to fetch it. This list of allowed protocols wins over the repository's settings.
    "GIT_ALLOW_PROTOCOL": "none",
    # From git 2.45 on: do not even try to fetch what a partial clone is missing.
    "GIT_NO_LAZY_FETCH": "1",
    # A commit hash has to mean that commit, not whatever `refs/replace` puts in its place.
    "GIT_NO_REPLACE_OBJECTS": "1",
    "LC_ALL": "C",
}
_HIDE_OWN_SETTINGS = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


@dataclass(frozen=True, slots=True)
class TreeEntry:
    path: str
    blob: str
    size: int | None
    """None for a submodule, and for a file whose content a partial clone does not have."""
    mode: str
    """``120000`` is a symbolic link, ``160000`` a submodule."""


@dataclass(frozen=True, slots=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    authored: datetime
    subject: str
    body: str


@dataclass(frozen=True, slots=True)
class Change:
    status: str
    """``A`` added, ``M`` modified, ``D`` deleted, ``T`` turned into another type, such as a link."""
    path: str


class GitRepository:
    """A repository that git agreed to open. ``root`` is its top folder, or the bare repository itself."""

    def __init__(self, root: Path, git_dir: str) -> None:
        self.root = root
        self._git_dir = git_dir

    @classmethod
    async def open(cls, path: str) -> Self:
        """``path`` may be the top folder, any folder inside it, the ``.git`` folder or a bare repository."""
        path = path.strip().strip('"')  # Windows puts quotes around a path that was copied from the file manager
        _refuse_remote(path)
        question = ("-C", path, "rev-parse", "--absolute-git-dir", "--is-inside-work-tree", "--show-toplevel")
        answer = await _run(*question, settings=_HIDE_OWN_SETTINGS)
        if "safe.directory" in answer.error:
            # The folder belongs to someone else. Git itself decides whether the user has declared it safe, which it can
            # only do with the user's settings in view. Every later call names the .git folder and is not asked again.
            answer = await _run(*question, settings={})
        found = answer.output.decode("utf-8", "surrogateescape").splitlines()
        if len(found) < 2:
            reason = answer.error.partition("\n\nSet the environment variable")[0]  # advice for people who work on git
            raise Invalid(f"Git cannot open {path}: {_one_line(reason)}")
        git_dir = found[0]
        root = found[2] if found[1] == "true" else git_dir
        _refuse_remote(root)  # a drive letter can stand for a network share
        return cls(Path(root), git_dir)

    @property
    def name(self) -> str:
        """``shop`` for ``C:/work/shop``, ``C:/work/shop/.git`` and ``C:/mirrors/shop.git``."""
        folder = self.root.parent if self.root.name == ".git" else self.root
        return folder.name.removesuffix(".git")

    async def resolve(self, ref: str) -> str:
        """Full hash of the commit that a branch, a tag, a hash or something like ``main~3`` stands for."""
        if ref.startswith("-"):
            raise Invalid("The name of a branch, tag or commit cannot start with a dash.")
        answer = await self._ask("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
        commit = answer.output.decode("ascii", "replace").strip()
        if not _HASH.fullmatch(commit):
            raise Invalid(f"This repository has no commit called {ref!r}.")
        return commit

    async def tree(self, commit: str) -> list[TreeEntry]:
        """Every file of a commit, in git's order, whichever folder the repository was opened from."""
        output = await self._read("ls-tree", "-r", "-z", "--long", "--full-tree", commit)
        entries = []
        for record in output.split(b"\0")[:-1]:
            details, _, path = record.partition(b"\t")
            mode, _, blob, size = details.decode("ascii").split()
            # A path that is not UTF-8 keeps its odd bytes, so that two such paths never look the same.
            entries.append(
                TreeEntry(path.decode("utf-8", "surrogateescape"), blob, int(size) if size.isdecimal() else None, mode)
            )
        return entries

    async def blobs(self, ids: Iterable[str]) -> dict[str, bytes]:
        """Contents by blob id, all read by one git process."""
        output = await self._read(
            "cat-file", "--batch", "--buffer", stdin="".join(f"{blob}\n" for blob in ids).encode()
        )
        contents = {}
        position = 0
        while position < len(output):
            line_end = output.index(b"\n", position)
            blob, *details = output[position:line_end].decode("ascii").split()
            if details == ["missing"]:
                raise IngestFailed(f"Object {blob[:12]} is missing from this repository. `git fsck` lists the damage.")
            start = line_end + 1
            end = start + int(details[1])
            contents[blob] = output[start:end]
            position = end + 1
        return contents

    async def read(self, commit: str, path: str) -> bytes:
        """One file as it was in a commit."""
        answer = await self._ask("cat-file", "blob", f"{commit}:{path}")
        if answer.code != 0:
            raise NotFound(f"{path} is not a file of commit {commit[:12]}.")
        return answer.output

    async def history(self, commit: str, limit: int | None = None) -> list[Commit]:
        """``commit`` and what led to it, newest first: every commit comes before its parents."""
        fields = "%x00".join(("", "%H", "%P", "%at", "%s", "%b", ""))
        count = [] if limit is None else [f"--max-count={limit}"]
        output = await self._read("rev-list", "--topo-order", "--encoding=UTF-8", *count, f"--format={fields}", commit)
        parts = output.decode("utf-8", "replace").split("\0")[:-1]
        return [
            # The date is read as seconds: old commits have time zones that no calendar knows.
            Commit(sha, tuple(parents.split()), datetime.fromtimestamp(int(seconds or 0), UTC), subject, body.strip())
            for _, sha, parents, seconds, subject, body in batched(parts, 6)
        ]

    async def changes(self, parent: str, commit: str) -> list[Change]:
        """Files that differ between two commits. A renamed file is one deleted and one added."""
        output = await self._read("diff-tree", "-r", "--no-renames", "--name-status", "-z", parent, commit)
        parts = output.decode("utf-8", "surrogateescape").split("\0")[:-1]
        return [Change(status, path) for status, path in batched(parts, 2)]

    async def changed_lines(self, parent: str, commit: str) -> dict[str, int]:
        """Lines added to and removed from each file between two commits, taken together. 0 for a binary file."""
        output = await self._read("diff-tree", "-r", "--no-renames", "--numstat", "-z", parent, commit)
        records = [record.split("\t", 2) for record in output.decode("utf-8", "surrogateescape").split("\0")[:-1]]
        return {path: sum(int(n) for n in (added, removed) if n != "-") for added, removed, path in records}

    async def change_counts(self, commit: str) -> dict[str, int]:
        """How many commits have touched each path, up to and including this one. Merges are not counted."""
        output = await self._read("log", "--no-merges", "--no-renames", "--name-only", "-z", "--format=", commit)
        return Counter(path for path in output.decode("utf-8", "surrogateescape").split("\0") if path)

    async def _ask(self, *arguments: str, stdin: bytes = b"") -> _Answer:
        return await _run(f"--git-dir={self._git_dir}", *arguments, stdin=stdin, settings=_HIDE_OWN_SETTINGS)

    async def _read(self, *arguments: str, stdin: bytes = b"") -> bytes:
        answer = await self._ask(*arguments, stdin=stdin)
        if answer.code != 0:
            # What git says may name the folder, which is nobody's business but the owner's.
            said = _one_line(answer.error.replace(self._git_dir, ".git"))
            raise IngestFailed(f"Git could not read this repository: {said}")
        return answer.output


async def read_lines(repo: Path, commit: str, path: str, first: int, last: int) -> list[str]:
    """Lines ``first`` to ``last`` of a file at a commit, with secrets masked. Shorter when the file ends earlier."""
    if holds_secrets(path):
        raise NotFound(f"{path} is never opened, because files of this name hold secrets.")
    content = await (await GitRepository.open(str(repo))).read(commit, path)
    # The whole file is masked, not the slice: a line from the middle of a key does not look like one.
    text, _ = scrub(decode(content), language(path))
    return split_lines(text)[first - 1 : last]


def decode(content: bytes) -> str:
    """A blob as text: UTF-8 without a byte order mark, with ``\\n`` at the end of a line. Odd bytes become ``�``."""
    return content.decode("utf-8-sig", "replace").replace("\r\n", "\n")


def split_lines(text: str) -> list[str]:
    """Cut at ``\\n`` only, as the parsers count. ``str.splitlines`` also cuts at form feeds and a few others."""
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def _refuse_remote(path: str) -> None:
    """Judge the text alone. Merely looking at a network path would already log on to the server it names."""
    if PureWindowsPath(path).drive.startswith("\\\\"):
        raise Invalid(
            "Network and device paths are not opened. Clone the repository to a folder on this machine first."
        )
    if not Path(path).is_absolute():
        raise Invalid("Give the full path of the repository, starting from the drive or the root folder.")


@dataclass(frozen=True, slots=True)
class _Answer:
    code: int
    output: bytes
    error: str


async def _run(*arguments: str, stdin: bytes = b"", settings: dict[str, str]) -> _Answer:
    """One git process from start to end. Whatever happens, none is left running."""
    if any("\0" in argument for argument in arguments):
        raise Invalid("A path or the name of a commit cannot contain a NUL character.")
    inherited = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    process = await asyncio.create_subprocess_exec(
        _git(),
        *_SWITCHES,
        *arguments,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=inherited | _ENVIRONMENT | settings,
        cwd=Path(__file__).parent,
        creationflags=_NO_WINDOW,
    )
    try:
        async with asyncio.timeout(_TIMEOUT_S):
            output, error = await process.communicate(stdin)
    except TimeoutError:
        raise Unavailable(
            f"Git did not finish within {_TIMEOUT_S:.0f} seconds. The repository may be very large or on a slow drive."
        ) from None
    finally:
        if process.returncode is None:
            _stop(process.pid)
        code = await process.wait()
    return _Answer(code, output, error.decode("utf-8", "replace"))


@cache
def _git() -> str:
    """Full path of git. The usual search is not used, because on Windows it also looks in the current folder."""
    name = "git.exe" if os.name == "nt" else "git"
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(folder, name)
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    raise Unavailable("Git was not found on PATH. Install it and start Blast Radius again.")


def _stop(pid: int) -> None:
    """End git and what it started. On Windows ``git.exe`` is often a starter: ending only that leaves git running."""
    with suppress(psutil.NoSuchProcess):
        starter = psutil.Process(pid)
        for process in (*starter.children(recursive=True), starter):
            with suppress(psutil.NoSuchProcess):
                process.kill()


def _one_line(message: str) -> str:
    return " ".join(message.split()).removeprefix("fatal: ")
