"""One way to turn text into search terms, used for source code at ingest and for tickets at query time.

Lucene's tokenizer keeps ``get_user_by_id``, ``getUserById`` and even ``self.repo.save`` as single words, so a ticket
that says "user" would match none of them. Here every identifier is indexed whole and as its parts.

The output contains only word characters in lower case. That also makes it safe as a Lucene query: no operator, field
prefix or quote can survive, whatever a ticket contains.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

_WORD = re.compile(r"\w+")
_PATH_LIKE = re.compile(
    r"(?<![\w.-])(?:[\w.-]+[\\/])+[\w.-]+|\b[\w-]+\.(?:py|pyi|tsx?|jsx?|mjs|cjs|sql|ya?ml|toml|json|css|md)\b"
)

# Function words plus the filler of tickets. They say nothing about code, but some are rare in code, and BM25 rewards
# rare words: without this list "should" and "when" pull in every test with a long name.
STOP_WORDS = frozenset(
    """
    a about above after again against all almost already also although always am an and another any anybody anyone
    anything are aren as at away back be became because become been before being below between both but by came can
    cannot could couldn did didn do does doesn doing don done down during each either else enough etc even ever every
    everybody everyone everything few for from further gave get gets getting give given gives go goes going gone got
    had hadn happen happened happening happens has hasn have haven having he hello her here hers herself hi him himself
    his how however i if in instead into is isn it its itself just keep keeps kind know known last let like likely ll
    look looked looking looks lot made make makes making many may maybe me might mine more most much must my myself
    need needed needs neither never next no nobody none nor not nothing now of off often ok okay on once one ones only
    onto or other others otherwise ought our ours ourselves out over own per perhaps please put quite rather re really
    reported reports said same saw say says see seem seemed seems seen shall she should shouldn since so some somebody
    somehow someone something sometimes somewhere soon still such take taken takes tell than thank thanks that the
    their theirs them themselves then there therefore these they thing things think this those though through thus to
    today together told too took toward towards tried tries try trying two under unless until up upon us use used uses
    using usually ve very via want wanted wants was wasn way we well went were weren what whatever when whenever where
    wherever whether which while who whoever whole whom whose why will with within without won would wouldn yes yet you
    your yours yourself yourselves
    """.split()
)


def split_identifier(name: str) -> list[str]:
    """``parseConfig``, ``parse_config`` and ``PARSE_CONFIG`` become ``parse config``; ``HTTPServer2``: ``http server``.

    Pure numbers are dropped.
    """
    words: list[str] = []
    for part in name.split("_"):
        start = 0
        for i in range(1, len(part) + 1):
            if i == len(part) or _is_boundary(part, i):
                words.append(part[start:i])
                start = i
    return [word.lower() for word in words if word and not word.isdigit()]


def _is_boundary(part: str, i: int) -> bool:
    before, here = part[i - 1], part[i]
    if before.isdigit() != here.isdigit():
        return True
    if before.islower() and here.isupper():
        return True
    following = part[i + 1] if i + 1 < len(part) else ""
    return before.isupper() and here.isupper() and following.islower()


def index_terms(text: str) -> Iterator[str]:
    """Every identifier in order, whole and in parts. Repeats are kept, because BM25 counts them."""
    for match in _WORD.finditer(text):
        word = match.group()
        parts = split_identifier(word)
        whole = word.lower().strip("_")
        if len(whole) > 1 and not whole.isdigit():
            yield whole
        if len(parts) > 1 or (parts and parts[0] != whole):
            yield from (part for part in parts if len(part) > 1 and part != whole)


def searchable(*texts: str) -> str:
    """The form in which text is stored for BM25."""
    return " ".join(term for text in texts for term in index_terms(text))


@dataclass(frozen=True, slots=True)
class Term:
    """A word of the ticket that is searched for, with its position in the original text."""

    text: str
    start: int
    end: int
    kind: Literal["identifier", "path", "word"]
    search: tuple[str, ...]


def ticket_terms(ticket: str) -> list[Term]:
    """Words worth searching for, in reading order. Each distinct word appears once, at its first position."""
    paths = [match.span() for match in _PATH_LIKE.finditer(ticket)]
    seen: set[str] = set()
    terms: list[Term] = []
    for match in _WORD.finditer(ticket):
        word = match.group()
        search = tuple(dict.fromkeys(t for t in index_terms(word) if t not in STOP_WORDS))
        if not search or word.lower() in STOP_WORDS or search[0] in seen:
            continue
        seen.add(search[0])
        inside_path = any(start <= match.start() < end for start, end in paths)
        looks_like_code = len(split_identifier(word)) > 1 or "_" in word.strip("_")
        kind: Literal["identifier", "path", "word"] = (
            "path" if inside_path else "identifier" if looks_like_code else "word"
        )
        terms.append(Term(text=word, start=match.start(), end=match.end(), kind=kind, search=search))
    return terms


def lucene_query(terms: list[Term], max_terms: int) -> str | None:
    """Terms joined by spaces, which Lucene reads as OR. None when the ticket has nothing to search for.

    Names from the code come first, so that a very long ticket loses its prose before it loses its identifiers.
    """
    ordered = sorted(terms, key=lambda term: term.kind == "word")
    words = list(dict.fromkeys(word for term in ordered for word in term.search))[:max_terms]
    return " ".join(words) or None
