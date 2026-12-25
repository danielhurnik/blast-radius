"""What becomes a symbol, and how it is described: its kind, its lines, its signature and its comment."""

from __future__ import annotations

import re
from collections.abc import Sequence

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript.names import FUNCTIONS, called, last_word
from blast_radius.ingest.parsers.nodes import first_line, header, last_line, text
from blast_radius.ingest.parsers.records import Defined, Name
from blast_radius.ingest.parsers.scopes import LOCAL_CLASS, LOCAL_FUNCTION, TYPE, By, Expression
from blast_radius.ingest.parsers.walk import Place
from blast_radius.models.domain import SymbolKind

_COMPONENT_MAKERS = frozenset("forwardRef lazy memo observer".split())
_HOOK = re.compile(r"use[A-Z0-9]")
_ONLY_TYPES = ("interface", "type")
_ALSO_TYPES = ("class", "component", "enum")


def define(
    draft: Draft,
    name: str,
    kind: SymbolKind,
    node: Node,
    value: Node | None,
    place: Place,
    *,
    decorators: Sequence[Node] = (),
    private: bool = False,
    overload: bool = False,
) -> str:
    """Add the symbol for ``node``, which gives ``value`` a name."""
    whole = place.export or node
    first = first_line(decorators[0] if decorators else whole)
    return draft.define(
        f"{place.prefix}{name}",
        kind,
        (first, last_line(whole)),
        signature=_signature(draft.source, node, value),
        doc=_documentation(draft, first),
        private=private,
        parent=place.owner,
        overload=overload,
    )


def declare(
    draft: Draft, name: str, kind: SymbolKind, node: Node, value: Node | None, place: Place, overload: bool = False
) -> str:
    """Bind a declared name. Returns its symbol, or inside of a function the symbol around it."""
    symbol, meaning = place.symbol, LOCAL_CLASS if kind in _ALSO_TYPES else LOCAL_FUNCTION
    if place.prefix is not None:
        in_namespace = place.owner is not None and place.export is None
        symbol = define(draft, name, kind, node, value, place, private=in_namespace, overload=overload)
        meaning = Expression(Name(Defined(symbol)))
    if kind not in _ONLY_TYPES:
        place.scope.bind(name, meaning, By.DEFINITION)
    if kind in _ONLY_TYPES or kind in _ALSO_TYPES:
        place.scope.bind(TYPE + name, meaning, By.DEFINITION)
    return symbol


def kind_of(name: str, value: Node | None) -> SymbolKind:
    """The kind of ``const name = value``. A function that shows markup turns into a component when that is seen."""
    if value is None:
        return "constant"
    if value.type == "class":
        return "class"
    if value.type in FUNCTIONS:
        return kind_of_function(name)
    makes_component = value.type == "call_expression" and last_word(called(value)) in _COMPONENT_MAKERS
    return "component" if makes_component and can_be_component(name) else "constant"


def kind_of_function(name: str) -> SymbolKind:
    return "hook" if _HOOK.match(name) else "function"


def can_be_component(name: str) -> bool:
    return name[0].isupper() or name == "default"


def _signature(source: bytes, node: Node, value: Node | None) -> str:
    """The source up to the code of a function or the body of a class, or all of it where there is neither."""
    if value is None:
        return header(source, node)
    end = value.child_by_field_name("body")
    if value.type == "arrow_function":
        end = next(child for child in value.children if child.type == "=>")
    parameters = value.child_by_field_name("parameters")
    comments = [child for child in parameters.children if child.type == "comment"] if parameters is not None else []
    return header(source, node, end, comments)


def _documentation(draft: Draft, line: int) -> str:
    """The first paragraph of the ``/** */`` comment that ends right above a line."""
    comment, draft.comment = draft.comment, None
    if comment is None or last_line(comment) not in (line - 1, line):
        return ""
    content = text(comment)
    paragraph: list[str] = []
    for row in content[3:-2].split("\n") if content.startswith("/**") else []:
        words = row.strip().removeprefix("*").strip()
        if words.startswith("@") or (paragraph and not words):
            break
        paragraph.append(words)
    return " ".join(paragraph)
