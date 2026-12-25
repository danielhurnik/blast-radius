"""Cuts files into the pieces that are searched and embedded.

Code is cut where its symbols begin and end, Markdown at headings, everything else into windows. The text of a chunk is
always a run of whole lines exactly as they are in the file, because every citation is a pair of line numbers.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from blast_radius.ingest.discover import SourceFile
from blast_radius.ingest.gitsource import split_lines
from blast_radius.ingest.ir import ChunkIR, SymbolIR
from blast_radius.ingest.parsers.records import ParsedFile
from blast_radius.retrieval.text import searchable

_LONGEST = 3_000
"""Characters in a chunk. The embedding model reads 2048 tokens, which is about 4000 characters of ordinary code."""
_LONGEST_TO_EMBED = 4_000
_SMALL = 1_200
"""Up to this size a class stays in one piece with its methods."""
_OVERLAP = 3
"""Lines that two pieces of something long have in common."""
_SHORT_CONSTANT = 3
"""Lines. Shorter constants stay together with the imports and settings around them."""


@dataclass(frozen=True, slots=True)
class _Piece:
    first: int
    last: int
    symbol: SymbolIR | None
    members: tuple[str, ...] = ()
    """Signatures of what was cut out of a class. Its header alone would say little about it."""


def chunk(file: SourceFile, parsed: ParsedFile | None) -> list[ChunkIR]:
    """``parsed`` is None for files that are not code."""
    lines = split_lines(file.text)
    if parsed is not None:
        pieces = _code(lines, parsed)
    elif file.language == "markdown":
        pieces = _sections(lines)
    else:
        pieces = iter([_Piece(1, len(lines), None)])
    chunks: list[ChunkIR] = []
    for piece in pieces:
        for first, last in _windows(lines, piece.first, piece.last):
            text = "\n".join(lines[first - 1 : last])
            name = _name(piece.symbol)
            title = f"{file.path} {name} ({piece.symbol.kind})" if piece.symbol and name else file.path
            chunks.append(
                ChunkIR(
                    id=f"{file.path}#{len(chunks)}",
                    file=file.path,
                    symbol=piece.symbol.id if piece.symbol else None,
                    start_line=first,
                    end_line=last,
                    text=text,
                    search_text=searchable(file.path, name, *piece.members, text),
                    embed_text="\n".join((title, text, *piece.members))[:_LONGEST_TO_EMBED],
                )
            )
    return chunks


def _name(symbol: SymbolIR | None) -> str:
    return symbol.qualname if symbol is not None and symbol.kind != "module" else ""


# -- code -------------------------------------------------------------------------------------------------------------


def _code(lines: Sequence[str], parsed: ParsedFile) -> Iterator[_Piece]:
    members: dict[str | None, list[SymbolIR]] = {}
    for symbol in parsed.symbols[1:]:
        members.setdefault(symbol.parent, []).append(symbol)
    mark = "#" if parsed.language == "python" else ("//", "/*", "*")
    module = parsed.symbols[0]

    def cut(first: int, last: int, owner: SymbolIR, inside: Sequence[SymbolIR]) -> Iterator[_Piece]:
        """The symbols in these lines, and what is left between them as pieces of ``owner``."""
        signatures = tuple(member.signature for member in inside) if owner is not module else ()
        position = first
        for symbol in sorted(inside, key=lambda symbol: (symbol.start_line, -symbol.end_line)):
            begin, end = symbol.start_line, min(symbol.end_line, last)
            if begin < position or (symbol.kind == "constant" and end - begin < _SHORT_CONSTANT):
                continue
            while begin > position and lines[begin - 2].lstrip().startswith(mark):
                begin -= 1  # the comment above belongs to it
            yield _Piece(position, begin - 1, owner, signatures)
            own = members.get(symbol.id, [])
            if own and sum(map(len, lines[begin - 1 : end])) > _SMALL:
                yield from cut(begin, end, symbol, own)
            else:
                yield _Piece(begin, end, symbol)
            position = end + 1
            signatures = ()  # once is enough
        yield _Piece(position, last, owner, signatures)

    return cut(1, len(lines), module, members.get(None, []))


# -- text -------------------------------------------------------------------------------------------------------------


def _sections(lines: Sequence[str]) -> Iterator[_Piece]:
    """Markdown, cut at its headings. A line with a ``#`` in a block of code is no heading."""
    first, fence = 1, ""
    for number, line in enumerate(lines, start=1):
        start = line.lstrip()[:3]
        if start in ("```", "~~~") and fence in ("", start):
            fence = "" if fence else start
        elif line.startswith("#") and not fence and line.lstrip("#").startswith(" "):
            yield _Piece(first, number - 1, None)
            first = number
    yield _Piece(first, len(lines), None)


def _windows(lines: Sequence[str], first: int, last: int) -> Iterator[tuple[int, int]]:
    """The lines from ``first`` to ``last``, in as many parts as they need. Parts that say nothing are left out."""
    while first <= last and not lines[first - 1].strip():
        first += 1
    while last >= first and not lines[last - 1].strip():
        last -= 1
    if not any(character.isalnum() for line in lines[first - 1 : last] for character in line):
        return
    start = first
    while True:
        end, size = start, len(lines[start - 1])
        while end < last and size + len(lines[end]) < _LONGEST:
            size += len(lines[end]) + 1
            end += 1
        yield start, end
        if end == last:
            return
        # Two pieces share a few lines, unless those are so long that there would be no progress.
        start = max(end + 1 - _OVERLAP, start + 1) if size < 2 * _LONGEST and end - start > 2 * _OVERLAP else end + 1
