"""Functions of every form: their parameters, what they return, and what ``this`` means in them."""

from __future__ import annotations

from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript.names import FUNCTIONS, annotated, possible_values
from blast_radius.ingest.parsers.javascript.symbols import declare, kind_of_function
from blast_radius.ingest.parsers.javascript.targets import catch, owner_of_this
from blast_radius.ingest.parsers.nodes import field, parts, text
from blast_radius.ingest.parsers.scopes import LOCAL_FUNCTION, RUNTIME, By, Expression, Scope
from blast_radius.ingest.parsers.walk import Next, Place, children

_MAKES_A_FIELD = ("accessibility_modifier", "override_modifier", "readonly")
"""``constructor(private store: Store)`` declares ``this.store`` as well."""


def function(draft: Draft, node: Node, place: Place, this: Expression | None = None) -> Next:
    """The inside of a function. ``place.result`` is its symbol, and without ``this`` the word means what it means
    outside."""
    inner = Scope("function", place.scope)
    if this is not None and node.type != "arrow_function":
        inner.bind("this", this)
    name, body = node.child_by_field_name("name"), node.child_by_field_name("body")
    if name is not None and node.type in FUNCTIONS:
        inner.bind(text(name), LOCAL_FUNCTION, By.DEFINITION)
    parameters, only = node.child_by_field_name("parameters"), node.child_by_field_name("parameter")
    returns = node.child_by_field_name("return_type")
    inside = replace(place.within(inner), result=None if returns is not None else place.result)
    if place.result is not None and returns is not None:
        draft.values.bind(place.result, annotated(returns), By.ANNOTATION, inner)
    found: Next = []
    for part in parts(node):
        if part == parameters:
            for parameter in parts(part):
                found += _parameter(draft, parameter, inside)
        elif part == only:
            inner.bind(text(part), RUNTIME)
        elif part not in (name, body) and part.type != "decorator":
            found.append((part, inside))
    if body is None:
        return found
    if body.type != "statement_block":
        _returned(draft, body, inside)
    return [*found, (body, inside)]


def _parameter(draft: Draft, node: Node, place: Place) -> Next:
    pattern = node.child_by_field_name("pattern") or node
    annotation, default = node.child_by_field_name("type"), node.child_by_field_name("value")
    value, by = (annotated(annotation), By.ANNOTATION) if annotation is not None else (RUNTIME, By.VALUE)
    found = [(part, place) for part in parts(node) if part.type == "decorator"]
    found += [(part, place) for part in (annotation, default) if part is not None]
    if pattern.type == "this":
        place.scope.bind("this", value, by)
        return found
    if any(child.type in _MAKES_A_FIELD for child in node.children) and (owner := owner_of_this(place)):
        draft.values.bind(f"{owner}.{text(pattern)}", value, by, place.scope)
    return [*found, *catch(draft, pattern, place, [value], by, place.scope)]


def _returned(draft: Draft, value: Node, place: Place) -> None:
    if place.result is not None:
        for possible in possible_values(value):
            draft.values.bind(place.result, possible, By.VALUE, place.scope)


def return_(draft: Draft, node: Node, place: Place) -> Next:
    for value in parts(node):
        _returned(draft, value, place)
    return children(draft, node, place)


def yield_(draft: Draft, node: Node, place: Place) -> Next:
    if place.result is not None:
        draft.values.bind(place.result, RUNTIME)
    return children(draft, node, place)


def declaration(draft: Draft, node: Node, place: Place) -> Next:
    name = text(field(node, "name"))
    overload = node.child_by_field_name("body") is None
    symbol = declare(draft, name, kind_of_function(name), node, node, place, overload)
    result = symbol if place.prefix is not None else None
    return function(draft, node, replace(place, symbol=symbol, result=result), RUNTIME)


def value(draft: Draft, node: Node, place: Place) -> Next:
    return function(draft, node, replace(place, result=None), RUNTIME)


def type_(draft: Draft, node: Node, place: Place) -> Next:
    """``(order: Order) => Invoice`` where a type is expected."""
    return function(draft, node, replace(place, result=None))
