"""Places that use something: names, calls, decorators, JSX elements and types."""

from __future__ import annotations

from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft, Kind
from blast_radius.ingest.parsers.javascript.names import bare, called, expression, imported_module, type_name
from blast_radius.ingest.parsers.javascript.symbols import can_be_component
from blast_radius.ingest.parsers.nodes import field, first_line, parts, text
from blast_radius.ingest.parsers.scopes import RUNTIME, TYPE, By, Expression, Scope
from blast_radius.ingest.parsers.walk import Next, Place, children

_WORDS = ("identifier", "shorthand_property_identifier", "super", "this")


def use(draft: Draft, node: Node, place: Place, kind: Kind = "REFERENCES") -> Next:
    """Note a name with its members. Returns what else is in there, like the call in ``shop(1).sell``."""
    line = first_line(field(node, "property") if node.type == "member_expression" else node)
    draft.use(place.symbol, kind, expression(node), place.scope, line)
    found: Next = []
    while True:
        node, types = bare(node)
        found += [(part, place) for part in types]
        if node.type != "member_expression":
            break
        node = field(node, "object")
    return found if node.type in _WORDS else [(node, place), *found]


def call(draft: Draft, node: Node, place: Place) -> Next:
    function = called(node)
    rest = [(part, place) for part in parts(node) if part != function]
    if module := imported_module(node):
        draft.add_import(module, (), first_line(node))
        return []
    if function.type == "super":
        constructor = Expression("super", ("constructor",))
        draft.use(place.symbol, "CALLS", constructor, place.scope, first_line(function))
        return rest
    return [*use(draft, function, place, "CALLS"), *rest]


def decorator(draft: Draft, node: Node, place: Place) -> Next:
    whole = parts(node)[0]
    if whole.type != "call_expression":
        return use(draft, whole, place)
    function = called(whole)
    return [*use(draft, function, place), *((part, place) for part in parts(whole) if part != function)]


def element(draft: Draft, node: Node, place: Place) -> Next:
    """``<Table rows={rows}>``. A single name in small letters is an element of the page, not one of ours."""
    symbol = draft.symbols[place.symbol]
    if symbol.kind == "function" and can_be_component(symbol.name):
        symbol.kind = "component"
    name = node.child_by_field_name("name")
    rest = [(part, place) for part in parts(node) if part != name]
    if name is None or name.type not in ("identifier", "member_expression") or text(name).islower():
        return rest
    return [*use(draft, name, place), *rest]


# -- types ----------------------------------------------------------------------------------------------------------


def type_use(draft: Draft, node: Node, place: Place) -> Next:
    draft.use(place.symbol, "REFERENCES", type_name(node), place.scope, first_line(node))
    return []


def condition(draft: Draft, node: Node, place: Place) -> Next:
    return children(draft, node, place.within(Scope("condition", place.scope)))


def inferred(draft: Draft, node: Node, place: Place) -> Next:
    """``infer T``. The whole condition around it knows the name."""
    home = place.scope
    while home.kind != "condition" and home.parent is not None:
        home = home.parent
    return type_variable(draft, node, replace(place, scope=home))


def type_variable(_draft: Draft, node: Node, place: Place) -> Next:
    """``T`` in ``<T extends Shop>`` and in ``[T in Keys]``."""
    name = node.child_by_field_name("name") or parts(node)[0]
    place.scope.bind(TYPE + text(name), RUNTIME, By.DEFINITION)
    return [(part, place) for part in parts(node) if part != name]


def type_predicate(_draft: Draft, node: Node, place: Place) -> Next:
    """``value is Shop``: the first word is a parameter."""
    return [(part, place) for part in parts(node)[1:]]


def index_signature(_draft: Draft, node: Node, place: Place) -> Next:
    """``[name: string]: Shop`` and ``[T in Keys]: Shop``."""
    inside, name = place.within(Scope("block", place.scope)), node.child_by_field_name("name")
    return [(part, inside) for part in parts(node) if part != name]
