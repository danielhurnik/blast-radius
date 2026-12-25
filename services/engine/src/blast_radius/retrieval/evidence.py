"""Picks the dozen pieces of code the model gets to see, and cuts a readable snippet from each."""

from __future__ import annotations

import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from blast_radius.graph.store import Row
from blast_radius.models.domain import Evidence, RankedFile, TicketTerm
from blast_radius.retrieval.config import EvidenceConfig
from blast_radius.retrieval.text import Term, index_terms


@dataclass(frozen=True, slots=True)
class FileFacts:
    language: str
    is_test: bool


class Span(Protocol):
    @property
    def start_line(self) -> int: ...
    @property
    def end_line(self) -> int: ...
    @property
    def symbol(self) -> str | None: ...


def choose_files(ranked: Sequence[RankedFile], cfg: EvidenceConfig) -> list[str]:
    """Mostly the top of the ranking, with a few places kept for files that depend on it.

    The ranking answers "which files will be edited". A reviewer also wants to see who uses those files, and such
    files rank lower. Unused places go back to the ranking. Tests are listed separately: whether a test covers the
    affected code is a fact of the graph, and small models tend to forget them. The result is in rank order.
    """
    chosen: list[str] = []

    def take(files: Sequence[RankedFile], places: int) -> None:
        for file in files:
            if places <= 0 or len(chosen) >= cfg.max_items:
                return
            if file.file not in chosen:
                chosen.append(file.file)
                places -= 1

    code = [file for file in ranked if not file.is_test]
    take(code, cfg.max_items - cfg.dependents)
    take([file for file in code if file.relation == "dependent"], cfg.dependents)
    take(code, cfg.max_items)
    order = {file.file: file.rank for file in ranked}
    return sorted(chosen, key=order.__getitem__)


def build_evidence(
    files: Sequence[RankedFile],
    *,
    spans: Mapping[str, Span | None],
    sources: Sequence[Row],
    symbols: Sequence[Row],
    terms: Sequence[Term],
    max_chars: int,
) -> list[Evidence]:
    """One item per file: the symbol that matched the ticket, or the one the graph walk arrived at."""
    lines = _lines_by_file(sources)
    by_id = {row["id"]: row for row in symbols}
    by_name = {(row["file"], row["qualname"]): row for row in reversed(symbols)}
    wanted = {word for term in terms for word in term.search}
    evidence: list[Evidence] = []
    for number, file in enumerate(files, start=1):
        text = lines.get(file.file, {})
        span = spans[file.file]
        focus: int | None = None
        symbol: Row | None = None
        if file.path:
            arrived = file.path[-1]
            focus = arrived.line if file.relation == "dependent" else None
            symbol = by_name.get((file.file, arrived.symbol or ""))
        elif span is not None and span.symbol is not None:
            symbol = by_id.get(span.symbol)
        if symbol is not None:
            start, end = symbol["start_line"], symbol["end_line"]
        elif span is not None:
            start, end = span.start_line, span.end_line
        elif focus is not None:
            start, end = max(1, focus - 3), focus + 12
        else:
            start, end = 1, 20
        if focus is None:
            focus = _line_with_most_terms(text, start, end, wanted)
        evidence.append(
            Evidence(
                id=f"E{number:02d}",
                file=file.file,
                symbol=symbol["qualname"] if symbol is not None else None,
                kind=symbol["kind"] if symbol is not None else "file",
                start_line=start,
                end_line=end,
                relation=file.relation,
                hops=file.hops,
                found_by=file.found_by,
                rank=file.rank,
                path=file.path,
                snippet=snippet(text, start, end, focus, max_chars),
            )
        )
    return evidence


def _lines_by_file(sources: Sequence[Row]) -> dict[str, dict[int, str]]:
    lines: dict[str, dict[int, str]] = {}
    for row in sources:
        target = lines.setdefault(row["file"], {})
        for offset, line in enumerate(row["text"].split("\n")):
            target[row["start_line"] + offset] = line
    return lines


def _line_with_most_terms(lines: Mapping[int, str], start: int, end: int, wanted: set[str]) -> int:
    """The line a reader of the ticket would look for; the first one if nothing matches."""
    best, best_count = start, 0
    for number in range(start, end + 1):
        count = len(wanted.intersection(index_terms(lines.get(number, ""))))
        if count > best_count:
            best, best_count = number, count
    return best


def snippet(lines: Mapping[int, str], start: int, end: int, focus: int, max_chars: int) -> str:
    """The whole symbol if it fits. Otherwise its first two lines, a gap, and the surroundings of ``focus``."""

    def text(numbers: Sequence[int]) -> str:
        return textwrap.dedent("\n".join(lines.get(number, "") for number in numbers)).strip("\n")

    everything = text(range(start, end + 1))
    if len(everything) <= max_chars:
        return everything
    head = [number for number in (start, start + 1) if number <= end]
    kept = set() if focus in head else {focus}
    room = max_chars - sum(len(lines.get(number, "")) + 1 for number in [*head, *kept]) - 10
    below, above = focus + 1, focus - 1
    while room > 0 and (below <= end or above > head[-1]):
        for number in (below, above):
            if head[-1] < number <= end and number not in kept:
                room -= len(lines.get(number, "")) + 1
                if room >= 0:
                    kept.add(number)
        below, above = below + 1, above - 1
    shown = [*head, *sorted(kept)]
    parts: list[str] = []
    previous = start - 1
    indent = min((len(line) - len(line.lstrip()) for n in shown if (line := lines.get(n, "")).strip()), default=0)
    for number in shown:
        if number != previous + 1:
            parts.append("...")
        parts.append(lines.get(number, "")[indent:])
        previous = number
    if previous < end:
        parts.append("...")
    return "\n".join(parts)[: max_chars + 40]


def term_hits(terms: Sequence[Term], sources: Sequence[Row]) -> list[TicketTerm]:
    """How many of the candidate files contain each searched word. Words found nowhere are left out."""
    words: dict[str, set[str]] = {}
    for row in sources:
        words.setdefault(row["file"], set()).update(index_terms(f"{row['file']} {row['text']}"))
    hits = []
    for term in terms:
        count = sum(term.search[0] in found for found in words.values())
        if count:
            hits.append(TicketTerm(text=term.text, start=term.start, end=term.end, kind=term.kind, hits=count))
    return hits
