"""Places that use something: names, calls, decorators, annotations and patterns that compare."""

from __future__ import annotations

from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft, Kind
from blast_radius.ingest.parsers.nodes import field, first_line, parts, text
from blast_radius.ingest.parsers.python.definitions import called
from blast_radius.ingest.parsers.python.names import expression, generic, last_word, unquoted
from blast_radius.ingest.parsers.scopes import Expression
from blast_radius.ingest.parsers.walk import Next, Place, children


def use(draft: Draft, node: Node, place: Place, kind: Kind = "REFERENCES") -> Next:
    """Note a name with its members. Returns what else is in there, like the call in ``shop(1).sell``."""
    line = place.line or first_line(field(node, "attribute") if node.type == "attribute" else node)
    draft.use(place.symbol, kind, expression(node), place.scope, line)
    while node.type in ("attribute", "parenthesized_expression", "await") and parts(node):
        node = parts(node)[0]
    return [] if node.type == "identifier" else [(node, place)]


def call(draft: Draft, node: Node, place: Place) -> Next:
    value = replace(place, annotation=False)
    return [*use(draft, field(node, "function"), value, "CALLS"), (field(node, "arguments"), value)]


def decorator(draft: Draft, node: Node, place: Place) -> Next:
    whole = parts(node)[0]
    rest = [(field(whole, "arguments"), place)] if whole.type == "call" else []
    return [*use(draft, called(node), place), *rest]


def keyword_argument(_draft: Draft, node: Node, place: Place) -> Next:
    return [(field(node, "value"), place)]


# -- annotations ----------------------------------------------------------------------------------------------------


def annotation(draft: Draft, node: Node, place: Place) -> Next:
    return children(draft, node, replace(place, annotation=True))


def arguments_of_type(draft: Draft, node: Node, place: Place) -> Next:
    """``Literal["open"]`` holds no type, and ``Annotated[Shop, "a note"]`` only one."""
    if not place.annotation:
        return children(draft, node, place)
    head, arguments = generic(node)
    if last_word(head) == "Literal":
        return [(head, place)]
    if last_word(head) != "Annotated":
        return [(head, place), *((argument, place) for argument in arguments)]
    notes = [part for note in arguments[1:] for part in (parts(note) if note.type == "type" else [note])]
    value = replace(place, annotation=False)
    return [(head, place), *((argument, place) for argument in arguments[:1]), *((note, value) for note in notes)]


def string(draft: Draft, node: Node, place: Place) -> Next:
    if not place.annotation:
        return children(draft, node, place)
    root = unquoted(node)
    if root is None or root.has_error:
        return []
    return [(root, replace(place, line=place.line or first_line(node)))]


# -- match ----------------------------------------------------------------------------------------------------------


def pattern_use(draft: Draft, node: Node, place: Place) -> Next:
    head, *members = map(text, parts(node))
    draft.use(place.symbol, "REFERENCES", Expression(head, tuple(members)), place.scope, first_line(node))
    return []


def class_pattern(draft: Draft, node: Node, place: Place) -> Next:
    name, *rest = parts(node)
    return [*pattern_use(draft, name, place), *((part, place) for part in rest)]


def keyword_pattern(_draft: Draft, node: Node, place: Place) -> Next:
    return [(part, place) for part in parts(node)[1:]]
