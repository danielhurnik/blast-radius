"""Chooses which files of a commit are indexed, and hands them on as text without secrets.

Names, types and sizes decide first, so that nothing is opened only to be thrown away. What is left out is counted by
reason. The text in ``SourceFile`` has its secrets masked already: nobody who works with it has to remember to do it.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass

from blast_radius.ingest.filenames import CODE, is_test, language, left_out
from blast_radius.ingest.gitsource import GitRepository, TreeEntry, decode, split_lines
from blast_radius.ingest.scrub import scrub
from blast_radius.settings import Settings

_LINK = "120000"
_SUBMODULE = "160000"
_LONGEST_PATH = 1_000
_LONG_LINE = 5_000
_LONG_ON_AVERAGE = 300


@dataclass(frozen=True, slots=True)
class SourceFile:
    path: str
    blob: str
    language: str
    is_test: bool
    text: str
    """The file with ``\\n`` line ends and masked secrets. Its line numbers are those of the file in git."""
    redacted: int


@dataclass(frozen=True, slots=True)
class Discovery:
    files: list[SourceFile]
    """By path."""
    skipped: dict[str, int]
    """Files left out, by reason."""


async def discover(repo: GitRepository, commit: str, limits: Settings) -> Discovery:
    skipped: Counter[str] = Counter()
    chosen: list[TreeEntry] = []
    total = 0
    # Code comes first: when a repository is over the limits, its data files are what the index can do without.
    for entry in sorted(await repo.tree(commit), key=lambda entry: (language(entry.path) not in CODE, entry.path)):
        reason = _refusal(entry, limits)
        size = entry.size or 0
        if reason is None and (len(chosen) == limits.max_files or total + size > limits.max_total_bytes):
            reason = "over_limit"
        if reason is None:
            chosen.append(entry)
            total += size
        else:
            skipped[reason] += 1
    contents = await repo.blobs({entry.blob for entry in chosen})
    # Masking the text of a large repository takes seconds. The server has other requests to answer meanwhile.
    files = await asyncio.to_thread(_read, sorted(chosen, key=lambda entry: entry.path), contents, skipped)
    return Discovery(files, dict(sorted(skipped.items())))


def _refusal(entry: TreeEntry, limits: Settings) -> str | None:
    if entry.mode == _LINK:
        return "link"
    if entry.mode == _SUBMODULE:
        return "submodule"
    # Control characters, bytes that are not UTF-8, or thousands of folders in one another.
    if not entry.path.isprintable() or len(entry.path) > _LONGEST_PATH:
        return "unreadable_name"
    if reason := left_out(entry.path):
        return reason
    if entry.size is None:
        return "not_in_this_clone"
    return "too_large" if entry.size > limits.max_file_bytes else None


def _read(entries: list[TreeEntry], contents: dict[str, bytes], skipped: Counter[str]) -> list[SourceFile]:
    files = []
    for entry in entries:
        content = contents[entry.blob]
        kind = language(entry.path)
        if b"\0" in content[:8000]:
            skipped["binary"] += 1
            continue
        text = decode(content)
        if _is_minified(text, kind):
            skipped["minified"] += 1
            continue
        masked, redacted = scrub(text, kind)
        files.append(SourceFile(entry.path, entry.blob, kind, is_test(entry.path), masked, redacted))
    return files


def _is_minified(text: str, kind: str) -> bool:
    lines = split_lines(text)
    if any(len(line) > _LONG_LINE for line in lines):
        return True
    # A short file with one long line is somebody's constant, so the average only counts from some size on.
    return kind in CODE and len(text) > max(_LONG_LINE, _LONG_ON_AVERAGE * len(lines))
