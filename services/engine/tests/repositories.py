"""Throwaway git repositories for tests, described as data and written by one git process.

They have no files in their working folder, only commits. That is all the product ever looks at.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from blast_radius.ingest.gitsource import _git

LINK = "120000"
SUBMODULE = "160000"

Content = str | bytes | tuple[str, str] | None
"""Text or bytes of a file, ``(LINK, target)``, ``(SUBMODULE, commit)``, or None to delete the file."""


@dataclass
class Commit:
    files: Mapping[str, Content]
    message: str | bytes = "change"
    date: str = "1700000000 +0000"
    branch: str = "main"
    start: str = ""
    """Commit to start a new branch from. Without it, a branch goes on where it is."""
    merges: list[str] = field(default_factory=list)


def git(folder: Path, *arguments: str, stdin: bytes = b"", **environment: str) -> str:
    """Run git the way the tests need it: without the settings of whoever runs them."""
    inherited = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    done = subprocess.run(
        [_git(), "-C", str(folder), *arguments],
        input=stdin,
        capture_output=True,
        check=True,
        env=inherited | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull} | environment,
    )
    return done.stdout.decode("utf-8", "replace").strip()


def make_repository(folder: Path, *commits: Commit | Mapping[str, Content], bare: bool = False) -> Path:
    """Create ``folder`` with these commits, oldest first. A plain mapping of files is a commit on ``main``."""
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, "init", "--quiet", "--initial-branch=main", *(["--bare"] if bare else []))
    if commits:
        add_commits(folder, *commits)
    return folder


def add_commits(folder: Path, *commits: Commit | Mapping[str, Content]) -> None:
    script = b"".join(_describe(commit if isinstance(commit, Commit) else Commit(commit)) for commit in commits)
    git(folder, "fast-import", "--quiet", "--force", "--date-format=raw-permissive", stdin=script)


def _describe(commit: Commit) -> bytes:
    message = commit.message if isinstance(commit.message, bytes) else commit.message.encode()
    lines = [
        f"commit refs/heads/{commit.branch}".encode(),
        f"author Robin <robin@example.com> {commit.date}".encode(),
        f"committer Robin <robin@example.com> {commit.date}".encode(),
        b"data %d\n%s" % (len(message), message),
    ]
    if commit.start:
        lines.append(f"from {commit.start}".encode())
    lines += [f"merge {parent}".encode() for parent in commit.merges]
    for path, content in commit.files.items():
        if content is None:
            lines.append(f"D {path}".encode())
        elif isinstance(content, tuple) and content[0] == SUBMODULE:
            lines.append(f"M {SUBMODULE} {content[1]} {path}".encode())
        else:
            mode, text = content if isinstance(content, tuple) else ("100644", content)
            body = text if isinstance(text, bytes) else text.encode()
            lines.append(f"M {mode} inline {path}".encode())
            lines.append(b"data %d\n%s" % (len(body), body))
    return b"\n".join(lines) + b"\n"
