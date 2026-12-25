"""Names that get a value from a pattern: ``const { host, port: [first] } = settings``, ``this.store = store``."""

from __future__ import annotations

from collections.abc import Sequence

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript.names import literal, member_name
from blast_radius.ingest.parsers.nodes import field, parts, text
from blast_radius.ingest.parsers.records import SOMETHING, Name, Own
from blast_radius.ingest.parsers.scopes import RUNTIME, By, Expression, Scope
from blast_radius.ingest.parsers.walk import Next, Place, children

_NAMES = ("identifier", "shorthand_property_identifier_pattern")


def catch(
    draft: Draft,
    pattern: Node,
    place: Place,
    meanings: Sequence[Expression] = (RUNTIME,),
    by: By = By.VALUE,
    home: Scope | None = None,
) -> Next:
    """Bind every name in a pattern to its part of the value: in ``home``, or where the name was declared.

    Returns what else is in there: defaults, keys, and targets like ``shops[0]``.
    """
    found: Next = []
    todo = [(pattern, tuple(meanings))]
    while todo:
        node, values = todo.pop()
        if node.type in _NAMES:
            for value in values:
                if home is None:
                    draft.assign(text(node), value, place.scope)
                else:
                    draft.bind(text(node), value, by, place.scope, home)
        elif node.type == "object_pattern":
            for part in parts(node):
                if part.type == "pair_pattern":
                    key = field(part, "key")
                    todo.append((field(part, "value"), _member(values, member_name(key))))
                    found.append((key, place))
                elif part.type == "object_assignment_pattern":
                    todo.append((field(part, "left"), _member(values, text(field(part, "left")))))
                    found.append((field(part, "right"), place))
                elif part.type == "rest_pattern":
                    todo.append((parts(part)[0], (RUNTIME,)))
                else:
                    todo.append((part, _member(values, text(part))))
        elif node.type == "array_pattern":
            todo += [(part, _member(values, SOMETHING)) for part in parts(node)]
        elif node.type == "rest_pattern":
            todo.append((parts(node)[0], (literal("Array"),)))
        elif node.type == "assignment_pattern":
            todo.append((field(node, "left"), values))
            found.append((field(node, "right"), place))
        elif node.type == "member_expression" and (owner := owner_of_this(place, field(node, "object"))):
            for value in values:
                draft.values.bind(f"{owner}.{member_name(field(node, 'property'))}", value, by, place.scope)
        else:
            found.append((node, place))
    return found


def caught_names(pattern: Node) -> list[str]:
    """The names that a pattern declares."""
    found, todo = [], [pattern]
    while todo:
        node = todo.pop()
        if node.type in _NAMES:
            found.append(text(node))
        elif node.type in ("assignment_pattern", "object_assignment_pattern"):
            todo.append(field(node, "left"))
        elif node.type == "pair_pattern":
            todo.append(field(node, "value"))
        else:
            todo += reversed(parts(node))
    return found


def owner_of_this(place: Place, node: Node | None = None) -> str | None:
    """The class or object that ``this`` belongs to, if it has a symbol. ``node`` has to be the word itself."""
    meaning = place.scope.first("this") if node is None or node.type == "this" else None
    origin = meaning.head.origin if meaning is not None and isinstance(meaning.head, Name) else None
    return origin.owner if isinstance(origin, Own) else None


def in_block(draft: Draft, node: Node, place: Place) -> Next:
    return children(draft, node, place.within(Scope("block", place.scope)))


def for_in(draft: Draft, node: Node, place: Place) -> Next:
    inside, left = place.within(Scope("block", place.scope)), field(node, "left")
    home = inside.scope if node.child_by_field_name("kind") is not None else None
    return [*catch(draft, left, inside, home=home), *((part, inside) for part in parts(node) if part != left)]


def catch_clause(draft: Draft, node: Node, place: Place) -> Next:
    inside, parameter = place.within(Scope("block", place.scope)), node.child_by_field_name("parameter")
    found = catch(draft, parameter, inside, home=inside.scope) if parameter is not None else []
    return [*found, *((part, inside) for part in parts(node) if part != parameter)]


def _member(values: Sequence[Expression], name: str) -> tuple[Expression, ...]:
    return tuple(value.then(name) for value in values) if name else (RUNTIME,)
