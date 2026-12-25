"""Statements that give a name its meaning: imports, assignments, loops, ``with``, ``except`` and ``match``."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.ir import symbol_id
from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.nodes import field, first_line, header, last_line, parts, text
from blast_radius.ingest.parsers.python.names import annotated, dotted, expression, last_word, possible_values, strings
from blast_radius.ingest.parsers.records import STAR, Defined, Imported, Name, Own
from blast_radius.ingest.parsers.scopes import CALL, RUNTIME, By, Expression, Scope
from blast_radius.ingest.parsers.walk import Next, Place, children
from blast_radius.models.domain import SymbolKind

_GROUPS = frozenset(
    "expression_list list list_pattern list_splat list_splat_pattern parenthesized_expression pattern_list tuple "
    "tuple_pattern dictionary_splat_pattern".split()
)
"""Targets that are made of other targets, as in ``a, (b, *c) = d``."""


def catch(
    draft: Draft, target: Node, place: Place, meanings: Sequence[Expression] = (RUNTIME,), by: By = By.VALUE
) -> Next:
    """Bind what a target names. Returns the targets that use something instead, like ``shops[0]``."""
    found: Next = []
    for leaf in leaves(target):
        name = text(leaf)
        key = _own_attribute(leaf, place)
        if leaf.type != "identifier" and key is None:
            found.append((leaf, place))
            continue
        values = meanings if leaf == target else (RUNTIME,)  # who gets what in ``a, b = c`` is not known
        if leaf.type == "identifier" and place.scope.home(name) is draft.top:
            key = symbol_id(draft.file.path, name)
            key = key if key in draft.symbols else None
            draft.top.bind(name, Expression(Name(Defined(key or draft.module))))
        elif leaf.type == "identifier":
            key = f"{place.owner}.{name}" if place.owner else None
            for value in values:
                place.scope.bind(name, value, by)
        if key is not None:
            for value in values:
                draft.values.bind(key, value, by, place.scope)
    return found


def leaves(target: Node) -> list[Node]:
    found, todo = [], [target]
    while todo:
        node = todo.pop()
        if node.type in _GROUPS:
            todo += reversed(parts(node))
        else:
            found.append(node)
    return found


def _own_attribute(node: Node, place: Place) -> str | None:
    """The key of ``self.store`` in ``Draft.values``, where ``self`` is what a method calls its receiver."""
    if node.type != "attribute" or field(node, "object").type != "identifier":
        return None
    receiver = place.scope.first(text(field(node, "object")))
    if receiver is None or not isinstance(receiver.head, Name) or not isinstance(receiver.head.origin, Own):
        return None
    return f"{receiver.head.origin.owner}.{text(field(node, 'attribute'))}"


# -- assignments ----------------------------------------------------------------------------------------------------


def assignment(draft: Draft, node: Node, place: Place) -> Next:
    targets: list[Node] = []
    annotation: Node | None = None
    value: Node | None = node
    while value is not None and value.type == "assignment":  # a = b = c is an assignment of an assignment
        targets.append(field(value, "left"))
        annotation = annotation or value.child_by_field_name("type")
        value = value.child_by_field_name("right")
    source = place
    if place.scope is draft.top:
        names = [text(leaf) for target in targets for leaf in leaves(target) if leaf.type == "identifier"]
        kind: SymbolKind = "type" if annotation and last_word(parts(annotation)[0]) == "TypeAlias" else "constant"
        symbols = [_constant(draft, name, node, kind) for name in names]
        source = replace(place, symbol=symbols[0]) if symbols else place
    declared = annotated(annotation, place.owner) if annotation else None
    meanings = [declared] if declared else possible_values(value) if value else [RUNTIME]
    found: Next = []
    for target in targets:
        found += catch(draft, target, place, meanings, By.ANNOTATION if declared else By.VALUE)
    if "__all__" in map(text, targets):
        draft.public |= strings(node)
    return [*found, *((part, source) for part in (annotation, value) if part is not None)]


def _constant(draft: Draft, name: str, statement: Node, kind: SymbolKind) -> str:
    """The symbol of a variable of the module. Only its first assignment makes one, and only if it has a name."""
    symbol = symbol_id(draft.file.path, name)
    if symbol in draft.symbols:
        return symbol
    if name in draft.top or name == "_" or name.startswith("__"):
        return draft.module
    return draft.define(
        name, kind, (first_line(statement), last_line(statement)), signature=header(draft.source, statement)
    )


def augmented(draft: Draft, node: Node, place: Place) -> Next:
    if text(field(node, "left")) == "__all__":
        draft.public |= strings(node)
    return children(draft, node, place)


def walrus(draft: Draft, node: Node, place: Place) -> Next:
    home = place.scope
    while home.kind == "block" and home.parent is not None:
        home = home.parent
    value = field(node, "value")
    return [
        *catch(draft, field(node, "name"), replace(place, scope=home), possible_values(value)),
        (value, place),
    ]


# -- blocks that bring names along ----------------------------------------------------------------------------------


def named(draft: Draft, node: Node, place: Place, *steps: str) -> Next:
    """``value as name``. The name stands for what ``steps`` make of the value."""
    value, target = parts(node)
    if target.type == "as_pattern_target":
        target = parts(target)[0]
    meaning = expression(value).then(*steps) if steps and value.type != "tuple" else RUNTIME
    return [(value, place), *catch(draft, target, place, [meaning])]


def with_(draft: Draft, node: Node, place: Place) -> Next:
    enter = "__aenter__" if node.children[0].type == "async" else "__enter__"
    clause, *rest = parts(node)
    found: Next = []
    for item in parts(clause):
        value = field(item, "value")
        found += named(draft, value, place, enter, CALL) if value.type == "as_pattern" else [(value, place)]
    return [*found, *((part, place) for part in rest)]


def except_(draft: Draft, node: Node, place: Place) -> Next:
    found: Next = []
    for part in parts(node):
        found += named(draft, part, place, CALL) if part.type == "as_pattern" else [(part, place)]
    return found


def for_(draft: Draft, node: Node, place: Place) -> Next:
    left = field(node, "left")
    return [*catch(draft, left, place), *((part, place) for part in parts(node) if part != left)]


def comprehension(draft: Draft, node: Node, place: Place) -> Next:
    inner = place.within(Scope("block", place.scope))
    found: Next = []
    source = place  # the first iterable does not see the names of the comprehension, everything else does
    for part in parts(node):
        if part.type == "for_in_clause":
            found += catch(draft, field(part, "left"), inner)
            found += [(right, source) for right in part.children_by_field_name("right")]
            source = inner
        else:
            found.append((part, inner))
    return found


def caught(draft: Draft, node: Node, place: Place) -> Next:
    """``*rest`` and ``**rest`` in a ``case``."""
    return catch(draft, parts(node)[0], place)


def return_(draft: Draft, node: Node, place: Place) -> Next:
    if place.result is not None:
        for value in parts(node):
            for possible in possible_values(value):
                draft.values.bind(place.result, possible, By.VALUE, place.scope)
    return children(draft, node, place)


def yield_(draft: Draft, node: Node, place: Place) -> Next:
    if place.result is not None:
        draft.values.bind(place.result, RUNTIME)
    return children(draft, node, place)


# -- names from elsewhere -------------------------------------------------------------------------------------------


def global_(draft: Draft, node: Node, place: Place) -> Next:
    for name in map(text, parts(node)):
        outer = place.scope.parent or draft.top
        place.scope.refer(name, draft.top if node.type == "global_statement" else outer.find(name) or outer)
    return []


def import_(draft: Draft, node: Node, place: Place) -> Next:
    for part in parts(node):
        alias = part.child_by_field_name("alias")
        module = dotted(field(part, "name") if alias else part)
        draft.add_import(module, (), first_line(node))
        shown = module if alias else module.partition(".")[0]
        place.scope.bind(text(alias) or shown, Expression(Name(Imported(shown))), By.IMPORT)
    return []


def import_from(draft: Draft, node: Node, place: Place) -> Next:
    module = dotted(field(node, "module_name"))
    names: list[str] = []
    for part in node.children_by_field_name("name"):
        alias = part.child_by_field_name("alias")
        name = dotted(field(part, "name") if alias else part)
        names.append(name)
        place.scope.bind(text(alias) or name, Expression(Name(Imported(module, name))), By.IMPORT)
    if any(child.type == "wildcard_import" for child in node.named_children):
        names.append(STAR)
        draft.file.stars.append(module)
    draft.add_import(module, tuple(names), first_line(node))
    return []
