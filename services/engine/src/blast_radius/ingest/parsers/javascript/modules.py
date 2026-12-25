"""What a file takes from others and gives to them: ``import`` and ``export``, ``require`` and ``module.exports``."""

from __future__ import annotations

from dataclasses import replace

from tree_sitter import Node

from blast_radius.ingest.ir import symbol_id
from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript import variables
from blast_radius.ingest.parsers.javascript.members import initial
from blast_radius.ingest.parsers.javascript.names import FUNCTIONS, bare, member_name, possible_values, string
from blast_radius.ingest.parsers.javascript.symbols import define, kind_of
from blast_radius.ingest.parsers.javascript.targets import caught_names
from blast_radius.ingest.parsers.nodes import field, first_line, parts, text
from blast_radius.ingest.parsers.records import STAR, Defined, Imported, Name, Own
from blast_radius.ingest.parsers.scopes import CALL, TYPE, By, Expression
from blast_radius.ingest.parsers.walk import Next, Place


def import_(draft: Draft, node: Node, place: Place) -> Next:
    source = node.child_by_field_name("source")
    module, names, whole = string(source) if source is not None else "", list[str](), False
    for clause in parts(node):
        if clause.type == "import_require_clause":  # import shop = require("./shop")
            module, whole = string(field(clause, "source")), True
            _bring_in(place, text(parts(clause)[0]), Imported(module))
        for part in parts(clause) if clause.type == "import_clause" else []:
            if part.type == "identifier":
                _bring_in(place, text(part), Imported(module, "default"))
                names.append("default")
            elif part.type == "namespace_import":
                _bring_in(place, text(parts(part)[0]), Imported(module))
                whole = True
            else:
                for name, alias in _specified(part):
                    _bring_in(place, alias, Imported(module, name))
                    names.append(name)
    draft.add_import(module, () if whole else tuple(names), first_line(node))
    return []


def export(draft: Draft, node: Node, place: Place) -> Next:
    source, declaration = node.child_by_field_name("source"), node.child_by_field_name("declaration")
    if source is not None:
        _pass_on(draft, node, string(source))
        return []
    if declaration is not None:
        is_default = any(child.type == "default" for child in node.children)
        for name in _declared(declaration) if place.prefix == "" else []:
            _publish(draft, "default" if is_default else name, name)
        return [(declaration, replace(place, export=node))]
    value = node.child_by_field_name("value")
    if any(child.type == "=" for child in node.children):  # export = shop
        value = parts(node)[-1]
    if value is not None:
        return _export_value(draft, "default", value, node, place)
    for clause in parts(node):
        for name, alias in _specified(clause) if clause.type == "export_clause" else []:
            _publish(draft, alias, name)
    return []


def assignment(draft: Draft, node: Node, place: Place) -> Next:
    """``module.exports = ...``, ``exports.sell = ...`` and ``Shop.sell = ...``, or a plain assignment."""
    left, right = field(node, "left"), field(node, "right")
    path = _path(left) if place.prefix == "" else []
    if path[:2] == ["module", "exports"]:
        path = path[1:]
    if path[:1] == ["exports"] and len(path) < 3:
        if right.type == "assignment_expression":  # exports = module.exports = ...
            return [(right, place)]
        if len(path) == 1 and right.type == "object":
            return [found for part in parts(right) for found in _export_member(draft, part, place)]
        return _export_value(draft, path[1] if len(path) == 2 else "default", right, node, place)
    members = [name for name in path[1:] if name != "prototype"]
    owner = draft.symbols.get(symbol_id(draft.file.path, path[0])) if len(members) == 1 else None
    if owner is None:
        return variables.assignment(draft, node, place)
    code = bare(right)[0]
    if code.type in FUNCTIONS:
        inside = place.members(owner)
        symbol = define(draft, members[0], "method", node, code, inside)
        return initial(draft, right, replace(inside, symbol=symbol), Expression(Name(Own(owner.id)), (CALL,)))
    for possible in possible_values(right):
        draft.values.bind(f"{owner.id}.{members[0]}", possible, By.VALUE, place.scope)
    return [(left, place.within()), (right, place.within())]


def _pass_on(draft: Draft, node: Node, module: str) -> None:
    """``export ... from "./other"``"""
    names: list[str] = []
    for clause in parts(node):
        if clause.type == "export_clause":
            for name, alias in _specified(clause):
                draft.export(alias, Expression(Name(Imported(module, name))))
                names.append(name)
        elif clause.type == "namespace_export":
            draft.export(text(clause).split()[-1], Expression(Name(Imported(module))))
    if any(child.type == STAR for child in node.children):
        names.append(STAR)
        draft.file.stars.append(module)
    draft.add_import(module, tuple(names), first_line(node))


def _export_value(draft: Draft, name: str, value: Node, statement: Node, place: Place) -> Next:
    """Something exported that has no name of its own in this file, or that is just another name."""
    code, types = bare(value)
    if code.type == "identifier":
        _publish(draft, name, text(code))
        return [(part, place.within()) for part in types]
    symbol = define(draft, name, kind_of(name, code), statement, code, place)
    draft.top.bind(name, Expression(Name(Defined(symbol))), By.DEFINITION)
    _publish(draft, name, name)
    return initial(draft, value, replace(place, symbol=symbol))


def _export_member(draft: Draft, node: Node, place: Place) -> Next:
    """One member of ``module.exports = { sell, buy: purchase, count() {} }``."""
    if node.type == "shorthand_property_identifier":
        _publish(draft, text(node), text(node))
        return []
    name = member_name(node.child_by_field_name("key") or node.child_by_field_name("name"))
    if not name:
        return [(node, place.within())]
    return _export_value(draft, name, node.child_by_field_name("value") or node, node, place)


def _publish(draft: Draft, name: str, local: str) -> None:
    """Export what this file calls ``local``. That can be a value, a type or both, and then the value counts."""
    draft.public.add(local)
    draft.export(name, Expression(local))
    draft.export(name, Expression(TYPE + local))


def _bring_in(place: Place, name: str, origin: Imported) -> None:
    """An import can be a value, a type or both. The importing file does not say."""
    for space in ("", TYPE):
        place.scope.bind(space + name, Expression(Name(origin)), By.IMPORT)


def _declared(declaration: Node) -> list[str]:
    """The names behind ``export``."""
    if declaration.type == "ambient_declaration":
        declaration = parts(declaration)[0]
    declarators = [part for part in parts(declaration) if part.type == "variable_declarator"]
    if declarators:
        return [name for declarator in declarators for name in caught_names(field(declarator, "name"))]
    name = declaration.child_by_field_name("name")
    return [text(name)] if name is not None else []


def _specified(clause: Node) -> list[tuple[str, str]]:
    """Every name in ``{ sell, buy as purchase, "other name" as other }``, and what it is called on the other side."""
    found = []
    for specifier in parts(clause):
        name, alias = field(specifier, "name"), specifier.child_by_field_name("alias")
        word = string(name) or text(name)
        found.append((word, (string(alias) or text(alias)) if alias is not None else word))
    return found


def _path(node: Node) -> list[str]:
    """``Shop.prototype.sell`` in words. Nothing if there is more than names in it."""
    members: list[str] = []
    while node.type == "member_expression" and len(members) < 3:
        members.append(text(field(node, "property")))
        node = field(node, "object")
    return [text(node), *reversed(members)] if node.type == "identifier" else []
