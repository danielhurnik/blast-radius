"""Turns a commit history into eval cases: the message is the ticket, the parent is the code, the diff is the answer.

Which commits count is decided by rules, not by anybody looking at them (docs/evals.md). A message is written by the
person who made the change, after the fact, and may give the answer away. So everything that names a file by its form is
taken out first, and what is left is still checked for the names of the edited files when the results are reported.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from blast_radius.ingest.filenames import CODE, language
from blast_radius.ingest.gitsource import Change, Commit
from blast_radius.retrieval.text import ticket_terms

MOST_FILES = 20
FEWEST_WORDS = 5

_KIND = r"(?:\w+(?:\([^)]*\))?!?:\s*)?"
"""``fix(router): `` in front of the subject."""
_REVERT = re.compile(rf"{_KIND}revert\b", re.IGNORECASE)
_REVERTS = re.compile(r"^This reverts commit [0-9a-f]{7,}", re.MULTILINE)
"""What git writes into the body, whatever somebody has made of the subject."""
_RELEASE = re.compile(rf"{_KIND}(?:v?\d+\.\d+\S*\s*$|bump\b|(?=.*\b(?:release|version)\b).*\d+\.\d+)", re.IGNORECASE)
_TRAILER = re.compile(r"\s*\w+(?:-\w+)+:\s.*")
"""``Co-authored-by: ``, ``Signed-off-by: ``, ``Change-Id: ``"""
_SCOPE = re.compile(r"^(\W*\w+) ?\([^)]*\)(!?:)")
"""Also in the body, where a squashed commit lists the subjects of its parts."""
_ADDRESS = re.compile(r"\w+://\S+")
_ISSUE = re.compile(r"\(?(?:[\w.-]+/[\w.-]+)?#\d+\)?|\bgh-\d+\b", re.IGNORECASE)
_WITH_DOTS = re.compile(r"[\w-]*(?:\.[\w-]+)+")
_DOTTED = re.compile(r"[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)+")


def why_not(commit: Commit, changes: Sequence[Change]) -> str | None:
    """The first rule that a commit breaks, or None if it becomes a case."""
    if len(commit.parents) != 1:
        return "not exactly one parent"
    if _REVERT.match(commit.subject) or _REVERTS.search(commit.body):
        return "a revert"
    if _RELEASE.match(commit.subject):
        return "a release or version bump"
    edited = edited_files(changes)
    if not any(language(file) in CODE for file in edited):
        return "no existing code file edited"
    if len(edited) > MOST_FILES:
        return f"more than {MOST_FILES} files edited"
    if len(ticket_terms(ticket_of(commit))) < FEWEST_WORDS:
        return f"fewer than {FEWEST_WORDS} words that say something"
    return None


def edited_files(changes: Sequence[Change]) -> list[str]:
    """Files that were there before and still are. New files cannot be found, and deleted ones are no edit."""
    return [change.path for change in changes if change.status == "M"]


def ticket_of(commit: Commit) -> str:
    """The message without anything that names a file by its form. Never looks at the answer."""
    lines = [commit.subject, *commit.body.splitlines()]
    return "\n".join(_strip(_SCOPE.sub(r"\1\2", line)) for line in lines if not _TRAILER.fullmatch(line)).strip()


def _strip(line: str) -> str:
    line = _ISSUE.sub(" ", _ADDRESS.sub(" ", line))
    return " ".join(word for word in line.split() if not _names_a_file(word))


def _names_a_file(word: str) -> bool:
    """Also when something is attached to the name, as in ``app.ts:42``, ``app.ts's`` or ``“app.ts”``."""
    is_path = "/" in word or "\\" in word
    return is_path or any(language(name) != "text" or _DOTTED.fullmatch(name) for name in _WITH_DOTS.findall(word))


def count_reasons(reasons: Sequence[str | None]) -> dict[str, int]:
    return dict(Counter(reason for reason in reasons if reason is not None).most_common())
