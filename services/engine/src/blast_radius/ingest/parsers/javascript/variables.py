"""``const``, ``let`` and ``var``, and assignments. At the top level they make symbols."""

from __future__ import annotations

from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript.members import initial
from blast_radius.ingest.parsers.javascript.names import FUNCTIONS, annotated, bare, imported_module, possible_values
from blast_radius.ingest.parsers.javascript.symbols import declare, kind_of
from blast_radius.ingest.parsers.javascript.targets import catch, caught_names
from blast_radius.ingest.parsers.nodes import field, parts, text
from blast_radius.ingest.parsers.scopes import NOTHING, By, Scope
from blast_radius.ingest.parsers.walk import Next, Place, children


def declaration(draft: Draft, node: Node, place: Place) -> Next:
    home = place.scope
    while node.type == "variable_declaration" and home.kind == "block" and home.parent is not None:
        home = home.parent
    declarators = [part for part in parts(node) if part.type == "variable_declarator"]
    if len(declarators) == 1:
        return _variable(draft, declarators[0], node, place, home)
    each = replace(place, export=None)
    return [found for declarator in declarators for found in _variable(draft, declarator, declarator, each, home)]


def _variable(draft: Draft, node: Node, statement: Node, place: Place, home: Scope) -> Next:
    pattern, value = field(node, "name"), node.child_by_field_name("value")
    annotation = node.child_by_field_name("type")
    if value is not None and imported_module(value) and place.export is None:  # const { sell } = require("./shop")
        inside = place.within()
        return [(value, inside), *catch(draft, pattern, inside, possible_values(value), By.IMPORT, home)]
    if place.prefix is not None and pattern.type == "identifier":
        return _symbol(draft, text(pattern), annotation, value, statement, place)
    inside = place.within()
    if place.prefix is not None:  # const { host, port } = settings
        symbols = [declare(draft, name, "constant", statement, None, place) for name in caught_names(pattern)]
        inside = replace(inside, symbol=symbols[0]) if symbols else inside
    by, known = By.VALUE, possible_values(value) if value is not None else [NOTHING]
    if annotation is not None:
        by, known = By.ANNOTATION, [annotated(annotation)]
    found = [(part, inside) for part in (annotation, value) if part is not None]
    return [*found, *catch(draft, pattern, inside, known, by, home)]


def _symbol(
    draft: Draft, name: str, annotation: Node | None, value: Node | None, statement: Node, place: Place
) -> Next:
    code = bare(value)[0] if value is not None else None
    symbol = declare(draft, name, kind_of(name, code), statement, code, place)
    found: Next = []
    if annotation is not None:
        found.append((annotation, replace(place.within(), symbol=symbol)))
        if code is None or code.type not in FUNCTIONS:
            draft.values.bind(symbol, annotated(annotation), By.ANNOTATION, place.scope)
    return [*found, *initial(draft, value, replace(place, symbol=symbol))] if value is not None else found


def assignment(draft: Draft, node: Node, place: Place) -> Next:
    left, right = field(node, "left"), field(node, "right")
    return [*catch(draft, left, place, possible_values(right)), (right, place)]


def augmented(draft: Draft, node: Node, place: Place) -> Next:
    """``shop ??= new Shop()`` can give a value. ``total += 1`` changes one."""
    if text(field(node, "operator")) in ("??=", "||="):
        return assignment(draft, node, place)
    return children(draft, node, place)
