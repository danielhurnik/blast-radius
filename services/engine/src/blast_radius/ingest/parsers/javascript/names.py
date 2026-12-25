"""What a piece of JavaScript stands for, as an ``Expression``: values, and the types that declare them."""

from __future__ import annotations

from tree_sitter import Node

from blast_radius.ingest.parsers.nodes import field, parts, text
from blast_radius.ingest.parsers.records import BUILTINS, Imported, Name
from blast_radius.ingest.parsers.scopes import (
    CALL,
    LOCAL_CLASS,
    LOCAL_FUNCTION,
    LONGEST_NAME,
    MOST_VALUES,
    NOTHING,
    RUNTIME,
    TYPE,
    Expression,
)

FUNCTIONS = frozenset("arrow_function function_expression generator_function".split())
METHODS = frozenset("abstract_method_signature method_definition method_signature".split())

_LITERALS = {
    "string": "String",
    "template_string": "String",
    "number": "Number",
    "true": "Boolean",
    "false": "Boolean",
    "regex": "RegExp",
    "array": "Array",
    "object": "Object",
}
_WRAPPERS = frozenset(
    "as_expression await_expression non_null_expression parenthesized_expression satisfies_expression".split()
)
"""What can stand around a value and leaves it what it is."""
_OF_A_PROMISE = frozenset("catch finally then".split())
_HANDED_ON = frozenset("Awaited NonNullable Partial Promise PromiseLike Readonly Required".split())
"""Generic types with the members of their argument, at the latest after ``await``."""
_PLAIN_TYPES = frozenset("literal_type predefined_type template_literal_type".split())
_OPEN_TYPES = frozenset("any object unknown".split())


# -- values ---------------------------------------------------------------------------------------------------------


def expression(node: Node) -> Expression:
    """Names, members and calls. Everything else is known at run time."""
    steps: list[str] = []
    head: str | Name = RUNTIME.head
    while len(steps) < LONGEST_NAME:
        kind = node.type
        if kind == "member_expression":
            steps.append(text(field(node, "property")))
            node = field(node, "object")
        elif kind in ("call_expression", "new_expression"):
            if module := imported_module(node):
                head = Name(Imported(module))
                break
            function = called(node)
            if last_word(function) in _OF_A_PROMISE:
                head = Name(Imported(BUILTINS, "Promise"))
                break
            steps.append(CALL)
            node = function
        elif kind == "subscript_expression" and (key := string(field(node, "index"))):
            steps.append(key)
            node = field(node, "object")
        elif kind == "as_expression" and len(parts(node)) == 2 and (shown := annotated(parts(node)[1])) != RUNTIME:
            return shown.then(*reversed(steps))
        elif kind in _WRAPPERS and parts(node):
            node = parts(node)[0]
        else:
            break
    if node.type in ("identifier", "shorthand_property_identifier", "this", "super"):
        head = text(node)
    elif node.type in ("null", "undefined"):
        head = NOTHING.head
    elif node.type in FUNCTIONS:
        head = LOCAL_FUNCTION.head
    elif node.type == "class":
        head = LOCAL_CLASS.head
    elif node.type in _LITERALS:
        head = Name(Imported(BUILTINS, _LITERALS[node.type]))
        steps.append(CALL)
    return Expression(head, tuple(reversed(steps)))


def possible_values(node: Node) -> list[Expression]:
    """``a ?? b`` can turn out to be either of them, like ``c ? a : b``. The ``{}`` in ``a ?? {}`` says nothing."""
    found, todo = [], [node]
    while todo:
        node = todo.pop()
        if node.type == "ternary_expression":
            todo += (field(node, "consequence"), field(node, "alternative"))
        elif node.type == "binary_expression" and text(field(node, "operator")) in ("??", "||"):
            todo += (field(node, "left"), field(node, "right"))
        elif node.type == "parenthesized_expression" and parts(node):
            todo.append(parts(node)[0])
        else:
            found.append(node)
    full = [node for node in found if node.type not in ("array", "object") or node.named_child_count]
    return [expression(node) for node in full or found] if len(found) <= MOST_VALUES else [RUNTIME]


def bare(node: Node) -> tuple[Node, list[Node]]:
    """A value without what is wrapped around it, and the types in the wrapping: ``{ ... } satisfies Routes``."""
    types: list[Node] = []
    while node.type in _WRAPPERS and parts(node):
        types += parts(node)[1:]
        node = parts(node)[0]
    return node, types


def called(node: Node) -> Node:
    return field(node, "constructor" if node.type == "new_expression" else "function")


def imported_module(node: Node) -> str:
    """``./shop`` for ``import("./shop")`` and ``require("./shop")``, else empty."""
    if node.type != "call_expression" or called(node).type not in ("identifier", "import"):
        return ""
    arguments = parts(field(node, "arguments")) if text(called(node)) in ("import", "require") else []
    return string(arguments[0]) if arguments else ""


# -- types ----------------------------------------------------------------------------------------------------------


def annotated(node: Node) -> Expression:
    """An object of the type that an annotation names."""
    while True:
        inner = parts(node)
        if node.type in ("type_annotation", "parenthesized_type", "readonly_type", "optional_type") and inner:
            node = inner[0]
        elif node.type == "union_type":
            choices = [choice for choice in _choices(node) if not _is_nothing(choice)]
            if len(choices) != 1:
                return RUNTIME
            node = choices[0]
        elif node.type == "generic_type" and text(field(node, "name")) in _HANDED_ON and parts(inner[1]):
            node = parts(inner[1])[0]
        elif node.type in ("type_identifier", "nested_type_identifier", "generic_type"):
            return type_name(node).then(CALL)
        elif node.type == "type_query" and inner:  # typeof shop
            return expression(inner[0])
        elif node.type == "member_expression":  # import("./shop").Shop
            return expression(node).then(CALL)
        elif node.type == "this_type":
            return Expression("this")
        elif node.type in ("array_type", "tuple_type"):
            return literal("Array")
        elif node.type in _PLAIN_TYPES and text(node) not in _OPEN_TYPES:
            return literal("Object")
        else:
            return RUNTIME


def type_name(node: Node) -> Expression:
    """``Shop`` or ``shops.Shop`` where a type is expected, without its arguments."""
    head, *members = words(field(node, "name") if node.type == "generic_type" else node)
    return Expression(TYPE + head, tuple(members))


def literal(kind: str) -> Expression:
    return Expression(Name(Imported(BUILTINS, kind)), (CALL,))


def _is_nothing(node: Node) -> bool:
    return node.type == "literal_type" and node.children[0].type in ("null", "undefined")


def _choices(node: Node) -> list[Node]:
    found, todo = [], [node]
    while todo:
        node = todo.pop()
        if node.type == "union_type":
            todo += parts(node)
        else:
            found.append(node)
    return found


# -- words ----------------------------------------------------------------------------------------------------------


def words(node: Node) -> list[str]:
    """All identifiers in a dotted name, in order."""
    found, todo = [], [node]
    while todo:
        node = todo.pop()
        if node.type.endswith("identifier") and not node.named_children:
            found.append(text(node))
        todo += reversed(node.named_children)
    return found


def last_word(node: Node) -> str:
    """``memo`` for ``React.memo``. Empty for anything but names."""
    if node.type == "member_expression":
        return text(field(node, "property"))
    return text(node) if node.type == "identifier" else ""


def string(node: Node) -> str:
    """The content of a plain string. Empty for everything else."""
    if node.type != "string":
        return ""
    return "".join(text(child) for child in node.named_children if child.type == "string_fragment")


def member_name(node: Node | None) -> str:
    """The name of a member if it is a word: neither ``"/orders"`` nor ``[Symbol.iterator]``."""
    if node is None or node.type == "computed_property_name":
        return ""
    name = string(node) or text(node)
    return name if name.removeprefix("#").replace("$", "_").isidentifier() else ""
