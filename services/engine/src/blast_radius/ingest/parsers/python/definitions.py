"""Functions, classes and type aliases: what becomes a symbol, and the scopes that they open."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.nodes import field, first_line, header, last_line, parts, text
from blast_radius.ingest.parsers.python.bindings import leaves
from blast_radius.ingest.parsers.python.names import annotated, expression, identifiers, is_private, last_word
from blast_radius.ingest.parsers.records import BUILTINS, Defined, Imported, Name, Own, Super
from blast_radius.ingest.parsers.scopes import CALL, LOCAL_CLASS, LOCAL_FUNCTION, RUNTIME, By, Expression, Scope
from blast_radius.ingest.parsers.walk import Next, Place
from blast_radius.models.domain import SymbolKind

_GET_THE_CLASS = frozenset("classmethod __new__ __init_subclass__ __class_getitem__".split())


def decorated(draft: Draft, node: Node, place: Place) -> Next:
    definition = field(node, "definition")
    visit = class_ if definition.type == "class_definition" else function
    return visit(draft, definition, place, [child for child in node.named_children if child.type == "decorator"])


def function(draft: Draft, node: Node, place: Place, decorators: Sequence[Node] = ()) -> Next:
    flavours = {text(field(node, "name")), *(last_word(called(decorator)) for decorator in decorators)}
    kind: SymbolKind = "method" if place.owner else "function"
    symbol = _define(draft, node, kind, place, decorators, "overload" in flavours)
    outside, found = _around(node, symbol, place, decorators)
    inner = Scope("function", outside.scope)
    receiver = None
    if place.owner:
        inner.bind("super", Expression(Name(Super(place.owner))), By.DEFINITION)
        if "staticmethod" not in flavours:
            receiver = Expression(Name(Own(place.owner)), () if flavours & _GET_THE_CLASS else (CALL,))
    found += _parameters(node, inner, outside, receiver)
    returns = node.child_by_field_name("return_type")
    if returns is not None:
        found.append((returns, outside))
        if place.prefix is not None:
            declared = annotated(returns, place.owner) or RUNTIME
            draft.values.bind(symbol, declared, By.ANNOTATION, outside.scope)
    result = symbol if place.prefix is not None and returns is None else None
    return [*found, (field(node, "body"), Place(inner, symbol, result=result))]


def class_(draft: Draft, node: Node, place: Place, decorators: Sequence[Node] = ()) -> Next:
    symbol = _define(draft, node, "class", place, decorators)
    outside, found = _around(node, symbol, place, decorators)
    superclasses = node.child_by_field_name("superclasses")
    for argument in parts(superclasses) if superclasses is not None else []:
        found.append((argument, outside))
        if argument.type != "keyword_argument" and place.prefix is not None:
            base = argument
            while base.type == "subscript":  # Repository[Order]
                base = field(base, "value")
            draft.extend(symbol, expression(base), outside.scope)
    scope = Scope("class", outside.scope)
    inside = outside.within(scope) if place.prefix is None else place.members(draft.symbols[symbol], scope)
    return [*found, (field(node, "body"), inside)]


def lambda_(_draft: Draft, node: Node, place: Place) -> Next:
    inner = Scope("function", place.scope)
    found = _parameters(node, inner, place, None)
    return [*found, (field(node, "body"), replace(place.within(inner), result=None))]


def type_alias(draft: Draft, node: Node, place: Place) -> Next:
    name, *parameters = identifiers(field(node, "left"))
    inner = Scope("block", place.scope)
    for parameter in parameters:
        inner.bind(parameter, RUNTIME, By.DEFINITION)
    symbol = place.symbol
    if place.prefix is None:
        place.scope.bind(name, LOCAL_CLASS, By.DEFINITION)
    else:
        symbol = draft.define(
            place.prefix + name,
            "type",
            (first_line(node), last_line(node)),
            signature=header(draft.source, node),
            private=is_private(name),
            parent=place.owner,
        )
        place.scope.bind(name, Expression(Name(Defined(symbol))), By.DEFINITION)
    return [(field(node, "right"), Place(inner, symbol, annotation=True))]


def called(decorator: Node) -> Node:
    """What stands behind the ``@``, without the arguments."""
    node = parts(decorator)[0]
    return field(node, "function") if node.type == "call" else node


def documentation(body: Node) -> str:
    """The first paragraph of a docstring, without the line that some draw under a title."""
    first = next(iter(parts(body)), None)
    if first is None or first.type != "expression_statement" or first.named_children[0].type != "string":
        return ""
    content = "".join(text(part) for part in first.named_children[0].named_children if part.type == "string_content")
    paragraph = re.split(r"\n\s*\n", content.strip(), maxsplit=1)[0]
    return "\n".join(line for line in paragraph.split("\n") if re.search(r"\w", line))


def _define(
    draft: Draft, node: Node, kind: SymbolKind, place: Place, decorators: Sequence[Node], overload: bool = False
) -> str:
    """Bind the name of a function or class. Returns its symbol, or inside of a function the symbol around it."""
    name, body = text(field(node, "name")), field(node, "body")
    if place.prefix is None:
        place.scope.bind(name, LOCAL_CLASS if kind == "class" else LOCAL_FUNCTION, By.DEFINITION)
        return place.symbol
    parameters = node.child_by_field_name("parameters")
    comments = [child for child in parameters.children if child.type == "comment"] if parameters else []
    colon = next((child for child in node.children if child.type == ":"), body)
    symbol = draft.define(
        place.prefix + name,
        kind,
        (first_line(decorators[0] if decorators else node), last_line(node)),
        signature=header(draft.source, node, colon, comments),
        doc=documentation(body),
        private=is_private(name),
        parent=place.owner,
        overload=overload,
    )
    place.scope.bind(name, Expression(Name(Defined(symbol))), By.DEFINITION)
    return symbol


def _around(node: Node, symbol: str, place: Place, decorators: Sequence[Node]) -> tuple[Place, Next]:
    """The place of what belongs to a definition, but sees the names outside of it: decorators, defaults, types."""
    outside = replace(place.within(), symbol=symbol, result=None)
    found = [(decorator, outside) for decorator in decorators]
    parameters = node.child_by_field_name("type_parameters")
    if parameters is not None:  # def first[T: Shop](...)
        outside = outside.within(Scope("block", outside.scope))
        for parameter in parts(parameters):
            while parameter.type != "identifier" and parts(parameter):
                parameter = parts(parameter)[0]
            outside.scope.bind(text(parameter), RUNTIME, By.DEFINITION)
        found.append((parameters, replace(outside, annotation=True)))
    return outside, found


def _parameters(node: Node, inner: Scope, outside: Place, receiver: Expression | None) -> Next:
    parameters = node.child_by_field_name("parameters")
    found: Next = []
    for parameter in parts(parameters) if parameters is not None else []:
        annotation = parameter.child_by_field_name("type")
        default = parameter.child_by_field_name("value")
        target = parameter.child_by_field_name("name") or parameter
        if parameter.type == "typed_parameter":
            target = parts(parameter)[0]
        declared = annotated(annotation) if annotation is not None else None
        if target.type in ("list_splat_pattern", "dictionary_splat_pattern"):
            many = "tuple" if target.type == "list_splat_pattern" else "dict"
            declared = Expression(Name(Imported(BUILTINS, many)), (CALL,))
        declared, receiver = receiver or declared, None
        for leaf in leaves(target):
            inner.bind(text(leaf), declared or RUNTIME, By.ANNOTATION if declared else By.VALUE, outside.scope)
        found += [(child, outside) for child in (annotation, default) if child is not None]
    return found
