"""Syntax trees: how to get one, and small questions to it."""

from __future__ import annotations

import time
from collections.abc import Iterable

from tree_sitter import Language, Node, Parser

_BETWEEN = frozenset("comment line_continuation ERROR".split())
_PIECE = 256
_LONGEST_HEADER = 1200


def read(language: Language, source: bytes) -> Node | None:
    """The syntax tree of a file, or None if the grammar takes 25 times longer for it than for real code.

    Broken source can make a grammar start over at every step: a megabyte of ``} -`` would keep the one for TypeScript
    busy for days. The limit is in processor time, so that a busy computer does not change what is found.
    """
    begin, patience = time.thread_time(), 0.5 + len(source) * 5e-6
    try:
        tree = Parser(language).parse(
            lambda start, _: source[start : start + _PIECE],  # a parser that has everything at once cannot be stopped
            progress_callback=lambda *_: time.thread_time() - begin > patience,
        )
    except ValueError:  # it was stopped
        return None
    return tree.root_node


def text(node: Node | None) -> str:
    return (node.text or b"").decode("utf-8", "replace") if node is not None else ""


def field(node: Node, name: str) -> Node:
    """A field that the grammar always fills. While it repairs broken source, it fills it with an empty node."""
    child = node.child_by_field_name(name)
    assert child is not None, f"{node.type} without {name}"
    return child


def first_line(node: Node) -> int:
    return node.start_point.row + 1


def last_line(node: Node) -> int:
    """The line of the last character. Some nodes include the line break after them."""
    end = node.end_point
    return max(end.row + (end.column > 0), first_line(node))


def parts(node: Node) -> list[Node]:
    """The children that the grammar asks for. Comments and such can stand between any two of them."""
    return [child for child in node.named_children if child.type not in _BETWEEN]


def header(source: bytes, node: Node, end: Node | None = None, comments: Iterable[Node] = ()) -> str:
    """The source from the start of ``node`` up to ``end``, without the given comments. What is very long is cut."""
    pieces, position = [], node.start_byte
    stop = min(end.start_byte if end is not None else node.end_byte, position + _LONGEST_HEADER)
    for comment in comments:
        pieces.append(source[position : min(comment.start_byte, stop)])
        position = comment.end_byte
    pieces.append(source[position:stop])
    return b" ".join(pieces).decode("utf-8", "ignore")  # the cut can go through a letter
