"""What a piece of Python stands for, as an ``Expression``: values, and the annotations that declare them."""

from __future__ import annotations

import re

import tree_sitter_python
from tree_sitter import Language, Node, Parser

from blast_radius.ingest.parsers.nodes import field, parts, text
from blast_radius.ingest.parsers.records import BUILTINS, Imported, Name, Own
from blast_radius.ingest.parsers.scopes import CALL, LONGEST_NAME, MOST_VALUES, NOTHING, RUNTIME, Expression

LANGUAGE = Language(tree_sitter_python.language())

_LITERALS = {
    "string": "str",
    "concatenated_string": "str",
    "integer": "int",
    "float": "float",
    "true": "bool",
    "false": "bool",
    "tuple": "tuple",
    "list": "list",
    "list_comprehension": "list",
    "dictionary": "dict",
    "dictionary_comprehension": "dict",
    "set": "set",
    "set_comprehension": "set",
    "generator_expression": "iter",
}
_HAND_ON = frozenset("getattr max min next sum eval vars".split())
"""Builtins that return what they were given, so their result can be anything."""
_WRAPPERS = frozenset("Annotated ClassVar Final NotRequired Optional ReadOnly Required".split())
"""``Optional[Shop]`` is a ``Shop`` as soon as somebody calls a method of it."""
_ANNOTATION = re.compile(r"[\w\s.,|()\[\]'\"]{1,200}")
"""What a type in quotes is made of. Other strings can keep the grammar busy, and a file has room for thousands."""


def expression(node: Node) -> Expression:
    """Names, members and calls. Everything else is known at run time."""
    steps: list[str] = []
    while len(steps) < LONGEST_NAME:
        kind = node.type
        if kind == "attribute":
            steps.append(text(field(node, "attribute")))
            node = field(node, "object")
        elif kind == "call":
            function = field(node, "function")
            if last_word(function) == "cast" and (made := _cast(node)):
                return made.then(*reversed(steps))
            if function.type == "identifier" and text(function) in _HAND_ON:
                break
            steps.append(CALL)
            node = function
        elif kind in ("parenthesized_expression", "await") and parts(node):
            node = parts(node)[0]
        else:
            break
    head = RUNTIME.head
    if node.type == "identifier":
        head = text(node)
    elif node.type == "none":
        head = NOTHING.head
    elif node.type in _LITERALS:
        head = Name(Imported(BUILTINS, _LITERALS[node.type]))
        steps.append(CALL)
    return Expression(head, tuple(reversed(steps)))


def possible_values(node: Node) -> list[Expression]:
    """``a or b`` can turn out to be either of them, and so can ``a if c else b``."""
    found, todo = [], [node]
    while todo:
        node = todo.pop()
        inner = parts(node)
        if node.type == "boolean_operator" and text(node.child_by_field_name("operator")) == "or":
            todo += inner
        elif node.type == "conditional_expression" and len(inner) == 3:
            todo += (inner[0], inner[2])
        else:
            found.append(node)
    return [expression(value) for value in found] if len(found) <= MOST_VALUES else [RUNTIME]


def annotated(node: Node, owner: str | None = None) -> Expression | None:
    """An object as an annotation declares it. None when the annotation leaves it to the value, like ``Final``."""
    result: tuple[str, ...] = (CALL,)
    while True:
        word = last_word(node)
        inner = parts(node)
        if node.type == "string":
            root = unquoted(node)
            if root is None:
                return RUNTIME
            node = root
        elif node.type in ("type", "parenthesized_expression", "module", "expression_statement") and len(inner) == 1:
            node = inner[0]
        elif node.type in ("union_type", "binary_operator"):
            choices = [choice for choice in _choices(node) if choice.type != "none" and text(choice) != "None"]
            if len(choices) != 1:
                return RUNTIME
            node = choices[0]
        elif node.type in ("generic_type", "subscript"):
            head, arguments = generic(node)
            word = last_word(head)
            if word in _WRAPPERS and arguments:
                node = arguments[0]
            elif word in ("type", "Type") and arguments:
                node, result = arguments[0], ()
            else:
                node = head
        elif word in ("ClassVar", "Final", "TypeAlias"):
            return None
        elif word == "Self" and owner:
            return Expression(Name(Own(owner)), result)
        elif node.type in ("identifier", "attribute"):
            return expression(node).then(*result)
        else:
            return RUNTIME


def last_word(node: Node) -> str:
    """``Optional`` for ``typing.Optional``, ``setter`` for ``@total.setter``. Empty for anything but names."""
    if node.type == "attribute":
        return text(field(node, "attribute"))
    return text(node) if node.type == "identifier" else ""


def generic(node: Node) -> tuple[Node, list[Node]]:
    """``dict`` and its two arguments for ``dict[str, Shop]``. The grammar has two shapes for it."""
    head, *arguments = parts(node)
    if arguments and arguments[0].type == "type_parameter":
        arguments = parts(arguments[0])
    return head, arguments


def unquoted(node: Node) -> Node | None:
    """The annotation inside of a string: ``"Shop | None"``."""
    content = "".join(text(child) for child in node.named_children if child.type == "string_content")
    return Parser(LANGUAGE).parse(content.encode()).root_node if _ANNOTATION.fullmatch(content) else None


def is_private(name: str) -> bool:
    return name.startswith("_") and not name.endswith("__")


def dotted(node: Node) -> str:
    """The name of a module, however it is spaced."""
    return "".join(text(node).split())


def identifiers(node: Node) -> list[str]:
    found, todo = [], [node]
    while todo:
        node = todo.pop()
        if node.type == "identifier":
            found.append(text(node))
        todo += reversed(node.named_children)
    return found


def strings(node: Node) -> set[str]:
    """What the strings in a piece of code say."""
    found, todo = set(), [node]
    while todo:
        node = todo.pop()
        if node.type == "string_content":
            found.add(text(node))
        todo += node.named_children
    return found


def _choices(node: Node) -> list[Node]:
    found, todo = [], [node]
    while todo:
        node = todo.pop()
        if node.type in ("union_type", "binary_operator", "type"):
            todo += parts(node)
        else:
            found.append(node)
    return found


def _cast(node: Node) -> Expression | None:
    """``cast(Shop, value)`` declares its value."""
    arguments = parts(field(node, "arguments"))
    return annotated(arguments[0]) if len(arguments) == 2 else None
