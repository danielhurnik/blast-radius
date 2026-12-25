"""Things that have members: classes, objects, interfaces, enums and namespaces.

Functions among the members of a class or of an object such as ``export const http = { get() {} }`` are symbols. Other
members are data: only their type is noted, or what they are another name for.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript.functions import function
from blast_radius.ingest.parsers.javascript.names import (
    FUNCTIONS,
    METHODS,
    annotated,
    bare,
    expression,
    last_word,
    member_name,
    possible_values,
    type_name,
)
from blast_radius.ingest.parsers.javascript.symbols import declare, define
from blast_radius.ingest.parsers.nodes import field, parts, text
from blast_radius.ingest.parsers.records import Name, Own, Super
from blast_radius.ingest.parsers.scopes import (
    CALL,
    LOCAL_CLASS,
    LOCAL_FUNCTION,
    NOTHING,
    RUNTIME,
    TYPE,
    By,
    Expression,
    Scope,
)
from blast_radius.ingest.parsers.walk import Next, Place, children
from blast_radius.models.domain import SymbolKind

_COMPONENT_CLASSES = frozenset("Component PureComponent".split())


def initial(draft: Draft, value: Node, place: Place, this: Expression | None = RUNTIME) -> Next:
    """The value of the symbol ``place.symbol``: a function, a class, an object with members, or anything else."""
    node, types = bare(value)
    inside = replace(place.within(), result=None)
    found = [(part, inside) for part in types]
    if node.type in FUNCTIONS or node.type in METHODS:
        return [*found, *function(draft, node, replace(inside, result=place.symbol), this)]
    if node.type == "class":
        return [*found, *_class(draft, node, place.members(draft.symbols[place.symbol]))]
    if node.type == "object":
        return [*found, *_object(draft, node, place.members(draft.symbols[place.symbol]))]
    for possible in possible_values(value):
        draft.values.bind(place.symbol, possible, By.VALUE, place.scope)
    return [(value, inside)]


# -- classes --------------------------------------------------------------------------------------------------------


def class_declaration(draft: Draft, node: Node, place: Place) -> Next:
    is_component = any(last_word(base) in _COMPONENT_CLASSES for base in _bases(node))
    symbol = declare(draft, text(field(node, "name")), "component" if is_component else "class", node, node, place)
    inside = replace(place.within(), symbol=symbol)
    decorators = [part for part in parts(place.export) if part.type == "decorator"] if place.export else []
    body = inside if place.prefix is None else place.members(draft.symbols[symbol])
    return [*((decorator, inside) for decorator in decorators), *_class(draft, node, body)]


def class_value(draft: Draft, node: Node, place: Place) -> Next:
    return _class(draft, node, place.within())


def _class(draft: Draft, node: Node, place: Place) -> Next:
    """What is in a class. Its members are symbols if ``place`` has an owner."""
    inner, owner = Scope("block", place.scope), place.owner
    inner.bind("this", Expression(Name(Own(owner)), (CALL,)) if owner else RUNTIME)
    inner.bind("super", Expression(Name(Super(owner))) if owner else RUNTIME)
    name, body = node.child_by_field_name("name"), field(node, "body")
    if name is not None and node.type == "class":
        inner.bind(text(name), LOCAL_CLASS, By.DEFINITION)
    if owner is not None:
        for base in _bases(node):
            draft.extend(owner, expression(base), inner)
    outside = replace(place.within(inner), result=None)
    found = [(part, outside) for part in parts(node) if part not in (name, body)]
    decorators: list[Node] = []
    for child in body.named_children:
        if child.type == "comment":
            draft.comment = child
        elif child.type == "decorator":
            decorators.append(child)
        else:
            decorators += [part for part in parts(child) if part.type == "decorator"]
            found += _member(draft, child, replace(place, scope=inner), None, decorators)
            decorators = []
    return found


def _bases(node: Node) -> list[Node]:
    found: list[Node] = []
    for heritage in (part for part in parts(node) if part.type == "class_heritage"):
        for part in parts(heritage):
            if part.type == "extends_clause":
                found += part.children_by_field_name("value")
            elif part.type != "implements_clause":
                found.append(part)
    return found


def _object(draft: Draft, node: Node, place: Place) -> Next:
    this = Expression(Name(Own(place.symbol)), (CALL,)) if place.owner else RUNTIME
    found: Next = []
    for child in node.named_children:
        if child.type == "comment":
            draft.comment = child
        else:
            found += _member(draft, child, place, this)
    return found


def _member(draft: Draft, node: Node, place: Place, this: Expression | None, decorators: Sequence[Node] = ()) -> Next:
    """One member of a class or an object. ``this`` is what the word means in the functions of an object."""
    inside, annotation = place.within(), node.child_by_field_name("type")
    label = next((label for key in ("name", "property", "key") if (label := node.child_by_field_name(key))), None)
    name = text(node) if node.type == "shorthand_property_identifier" else member_name(label)
    value = node.child_by_field_name("value") or node
    code = bare(value)[0]
    is_function = code.type in FUNCTIONS or code.type in METHODS
    if name and place.prefix is not None and (is_function or _has_functions(code)):
        kind: SymbolKind = "method" if is_function else "constant"
        private, overload = _is_private(node), node.type == "method_signature"
        symbol = define(draft, name, kind, node, code, place, decorators=decorators, private=private, overload=overload)
        around = [(part, replace(inside, symbol=symbol)) for part in (*decorators, annotation) if part is not None]
        return [*around, *initial(draft, value, replace(place, symbol=symbol), this)]
    if name and place.owner is not None:
        by = By.ANNOTATION if annotation is not None else By.VALUE
        for possible in _known(node, annotation):
            draft.values.bind(f"{place.owner}.{name}", possible, by, place.scope)
    around = [(decorator, inside) for decorator in decorators]
    if is_function and value == node:
        return [*around, *function(draft, node, inside, this)]
    if label is None:  # { sell }, { ...others }, static { }
        return [*around, (node, inside)]
    rest = [part for part in parts(node) if part.type != "decorator" and (part != label or not name)]
    return [*around, *((part, inside) for part in rest)]


def _known(node: Node, annotation: Node | None) -> list[Expression]:
    """What a member that is no function can be."""
    if annotation is not None:
        return [_declared(annotation)]
    value = node.child_by_field_name("value")
    if value is not None or node.type == "shorthand_property_identifier":
        return possible_values(value or node)
    return [NOTHING]


def _declared(annotation: Node, *, is_function: bool = False) -> Expression:
    """What a member holds. For a function that is enough to know that the member is there."""
    is_function = is_function or [part.type for part in parts(annotation)] == ["function_type"]
    known = annotated(annotation)
    return LOCAL_FUNCTION if is_function and known == RUNTIME else known


def _is_private(node: Node) -> bool:
    return any(
        child.type == "private_property_identifier"
        or (child.type == "accessibility_modifier" and text(child) != "public")
        for child in node.children
    )


def _has_functions(node: Node) -> bool:
    """An object in an object is a symbol when it has functions, because they need a parent."""
    if node.type != "object":
        return False
    values = [part.child_by_field_name("value") or part for part in parts(node)]
    return any(value.type in METHODS or bare(value)[0].type in FUNCTIONS for value in values)


# -- types ----------------------------------------------------------------------------------------------------------


def interface(draft: Draft, node: Node, place: Place) -> Next:
    name, body = field(node, "name"), field(node, "body")
    symbol = declare(draft, text(name), "interface", node, node, place)
    inside = replace(place.within(Scope("block", place.scope)), symbol=symbol)
    for clause in parts(node) if place.prefix is not None else []:
        for base in clause.children_by_field_name("type") if clause.type == "extends_type_clause" else []:
            draft.extend(symbol, type_name(base), inside.scope)
    found = [(part, inside) for part in parts(node) if part not in (name, body)]
    return [*found, (body, replace(inside, owner=symbol) if place.prefix is not None else inside)]


def type_alias(draft: Draft, node: Node, place: Place) -> Next:
    name, value = field(node, "name"), field(node, "value")
    symbol = declare(draft, text(name), "type", node, None, place)
    inside = replace(place.within(Scope("block", place.scope)), symbol=symbol)
    found = [(part, inside) for part in parts(node) if part not in (name, value)]
    if place.prefix is not None and value.type == "object_type":
        return [*found, (value, replace(inside, owner=symbol))]
    if place.prefix is not None:
        draft.values.bind(symbol, annotated(value), By.ANNOTATION, inside.scope)
    return [*found, (value, inside)]


def signature(draft: Draft, node: Node, place: Place) -> Next:
    """A member of an interface. It is no symbol, but its type is worth knowing."""
    name = member_name(field(node, "name"))
    declared = node.child_by_field_name("type") or node.child_by_field_name("return_type")
    if place.owner is not None and name and declared is not None:
        value = _declared(declared, is_function=node.type == "method_signature")
        draft.values.bind(f"{place.owner}.{name}", value, By.ANNOTATION, place.scope)
    inside = place.within()
    return function(draft, node, inside) if node.type == "method_signature" else children(draft, node, inside)


def enum(draft: Draft, node: Node, place: Place) -> Next:
    symbol = declare(draft, text(field(node, "name")), "enum", node, node, place)
    return [(field(node, "body"), replace(place.within(), symbol=symbol))]


def namespace(draft: Draft, node: Node, place: Place) -> Next:
    name, body = field(node, "name"), node.child_by_field_name("body")
    scope = Scope("block", place.scope)
    inside = place.within(scope)
    if name.type != "string":  # not: declare module "other"
        symbol = declare(draft, text(name), "constant", node, node, place)
        place.scope.bind(TYPE + text(name), Expression(text(name)), By.DEFINITION)
        if place.prefix is not None:
            inside = place.members(draft.symbols[symbol], scope)
    return children(draft, body, inside) if body is not None else []
