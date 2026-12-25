"""Finds the names of code in a sentence: files, functions, columns, settings.

The checker sends a plan back when it names something that does not exist, so a false alarm costs a good plan. A word
only counts as a name when its shape or the words around it say so. Some cases stay open: `` `save` `` may be a function
or a button, ``GitHub`` looks like a class, ``'on_hold'`` is mostly a value, and ``round`` comes with the language but
may be defined here as well. Those are marked, and they matter only if they turn out to exist.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

from blast_radius.agent.standard_names import PRODUCT_FILES, STANDARD, STANDARD_OWNERS


@dataclass(frozen=True, slots=True)
class Name:
    text: str
    """As it is written, without backticks, arguments and line numbers."""
    parts: tuple[str, ...]
    """What has to exist: the path, or those parts of a dotted name that say something."""
    owner: str | None = None
    """First part of a dotted name. If that is a package, the rest is defined there and not in the repository."""
    is_path: bool = False
    is_certain: bool = True
    """False for a word that could just as well be plain English or part of the language."""


_EXTENSIONS = (
    "py|pyi|ipynb|tsx?|jsx?|mjs|cjs|vue|svelte|s?css|less|html|json|ya?ml|toml|ini|md|mdx|rst|txt|csv|xml|svg|sql|sh"
    "|ps1|bat|graphql|proto|go|rs|java|kt|rb|php|cpp|hpp|cs|swift|lock|png|jpe?g|gif|ico|pdf|docx?|xlsx?|zip|db|sqlite"
)
_WORD = r"[^\W\d][\w$]*"
_DOTTED = rf"{_WORD}(?:(?:\.|::|\#){_WORD})*"
_TOKEN = re.compile(
    # In front of a path, `*`, `}` and `>` say that it is the rest of a pattern such as `<id>.yaml`.
    rf"(?<![\w./\\~*}}>$-])(?P<path>[@~]?(?:\.{{0,2}}[/\\])?(?:[\w.-]+[/\\])*[\w.-]*\w\.(?:{_EXTENSIONS}))"
    r"(?![\w(/\\*]|[.-]\w)"
    rf"|(?<![\w.$/\\-])(?P<name>{_DOTTED})(?P<call>\(\)?)?"
)
_ALONE = re.compile(rf"[@#<]?(?P<name>{_DOTTED})(?P<call>\(\))?/?>?|\.(?P<member>{_WORD})(?P<member_call>\(\))?")
_MARKED = re.compile(r"`+(?P<code>[^`]+)`+|(?<!\w)(?P<quote>['\"])(?P<quoted>[^'\"`]+)(?P=quote)(?!\w)")
_ADDRESS = re.compile(r"\w+://[^\s`]+|\bwww\.[^\s`]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LITERAL = re.compile(r"\"[^\"]*\"|'[^'\s]*'")

_KINDS_OF_CODE = (
    "(?:function|method|class|component|hook|helper|module|constant|variable|parameter|argument|field|column|table"
    "|interface|enum|decorator)s?"
)
_KIND_BEFORE = re.compile(rf"\b{_KINDS_OF_CODE}(?: called| named)?:? $", re.IGNORECASE)
_KIND_AFTER = re.compile(rf" {_KINDS_OF_CODE}\b", re.IGNORECASE)

_DOMAIN_ENDINGS = frozenset("ai app co com cz de dev edu eu gov io land net org uk".split())
_HAVE_A_JSON_PROPERTY = frozenset("app body c ctx data r reply req request res resp response result".split())


def names_in(text: str) -> list[Name]:
    """Every name once, in reading order."""
    found: dict[str, Name] = {}
    for name in _all_names(_ADDRESS.sub(" ", text)):
        if name.text not in found or name.is_certain:
            found[name.text] = name
    return list(found.values())


def _all_names(text: str) -> Iterator[Name]:
    end = 0
    for span in _MARKED.finditer(text):
        yield from _in_prose(text[end : span.start()])
        end = span.end()
        has_kind = bool(_KIND_BEFORE.search(text[: span.start()]) or _KIND_AFTER.match(text[end:]))
        if span["code"]:
            yield from _in_backticks(span["code"].strip(), has_kind)
        else:
            yield from _in_quotes(span["quoted"].strip(), has_kind)
    yield from _in_prose(text[end:])


def _in_quotes(text: str, has_kind: bool) -> Iterator[Name]:
    """Quotes are for values and for labels on the screen, unless the words around them say otherwise."""
    for name in _in_backticks(text, has_kind):
        yield name if has_kind or name.is_path else replace(name, is_certain=False)


def _in_backticks(code: str, has_kind: bool) -> Iterator[Name]:
    start = _TOKEN.match(code)
    alone = _ALONE.fullmatch(code)
    if alone and not (start and start["path"]):
        name = alone["name"] or alone["member"]
        is_called = bool(alone["call"] or alone["member_call"])
        # `GET` and `SQL` are not names, not even in "the `GET` method".
        is_certain = is_called or _is_telling(name) or (has_kind and not name.isupper())
        yield from _identifier(name, is_certain=is_certain)
        return
    # Several words, such as a call with arguments. The plain ones among them say too little.
    for match in _TOKEN.finditer(_LITERAL.sub(" ", code)):
        if match["path"]:
            yield from _path(match["path"])
        elif match["call"] or _is_telling(match["name"]):
            yield from _identifier(match["name"])


def _in_prose(text: str) -> Iterator[Name]:
    for match in _TOKEN.finditer(text):
        name = match["name"]
        if match["path"]:
            if match["path"].lower() not in PRODUCT_FILES:
                yield from _path(match["path"])
        elif match["call"] == "()" or any(map(_is_code_shaped, _split(name))) or _is_lower_case_and_dotted(name):
            yield from _identifier(name)
        elif _is_pascal_case(name):
            yield from _identifier(name, is_certain=_KIND_AFTER.match(text[match.end() :]) is not None)


def _path(text: str) -> Iterator[Name]:
    path = re.sub(r"^[@~]?(?:\.{0,2}/)+", "", text.replace("\\", "/"))
    stem, _, ending = path.rpartition(".")
    if ending != "json" or stem.rpartition(".")[2].lower() not in _HAVE_A_JSON_PROPERTY:
        yield Name(path, (path,), is_path=True)


def _identifier(text: str, *, is_certain: bool = True) -> Iterator[Name]:
    *owners, last = _split(text)
    owner = owners[0] if owners else None
    # In `fees.compute`, `fees` may be a module, but also a local variable. Only its shape can tell.
    parts = [part for part in owners if _is_code_shaped(part) or _is_pascal_case(part)] + [last]
    own = tuple(dict.fromkeys(part for part in parts if part not in STANDARD and len(part) > 1))
    if own and owner not in STANDARD_OWNERS:
        yield Name(text, own, owner=owner, is_certain=is_certain)
    elif len(last) > 1:
        yield Name(text, (last,), owner=owner, is_certain=False)


def _split(name: str) -> list[str]:
    return re.split(r"\.|::|#", name)


def _is_telling(name: str) -> bool:
    """The shape alone says that it is code, given that it stands in backticks."""
    return _is_dotted(name) or _is_code_shaped(name) or _is_pascal_case(name)


def _is_code_shaped(word: str) -> bool:
    """``round_minor``, ``roundMinor`` and ``MAX_HOPS``, but not ``_emphasis_``, and not brands such as ``eBay``."""
    core = word.strip("_$")
    return "_" in core or re.match(r"[a-z]{2}[a-z0-9]*[A-Z]", core) is not None


def _is_pascal_case(word: str) -> bool:
    return re.fullmatch(r"[A-Z][a-z0-9]+[A-Z]\w*", word) is not None


def _is_dotted(name: str) -> bool:
    """``FeeTable.compute``, but not ``example.com``."""
    parts = _split(name)
    return len(parts) > 1 and not (name.islower() and parts[-1] in _DOMAIN_ENDINGS)


def _is_lower_case_and_dotted(name: str) -> bool:
    """``fees.compute``, but not two sentences without a space between them."""
    return name.islower() and _is_dotted(name)
