"""The way through a syntax tree that the parsers of both languages share.

A visit gets a node and the place it stands in, notes in the draft what the node binds or uses, and returns what to
visit next. All of that waits in a list, because a hostile file can nest deeper than the call stack.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from tree_sitter import Node

from blast_radius.ingest.ir import SymbolIR
from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.scopes import Scope

_DEEPEST = 10
"""Members in members that are still symbols. Each has the names of all that are around it in its own."""


@dataclass(frozen=True, slots=True)
class Place:
    scope: Scope
    symbol: str
    """The symbol that the code belongs to."""
    prefix: str | None = None
    """What the names of symbols defined here begin with: ``Shop.`` in a class. None where nothing becomes a symbol."""
    owner: str | None = None
    """The class or object that has this code directly in its body."""
    result: str | None = None
    """The function that a ``return`` belongs to, unless its result is declared."""
    annotation: bool = False
    """Python: a string here is a type in quotes."""
    line: int = 0
    """Python: the line of a type in quotes. The names in it do not know."""
    export: Node | None = None
    """JavaScript: the ``export`` around a definition. Its decorators can stand there."""

    def within(self, scope: Scope | None = None) -> Place:
        """Code in this place that makes no symbols: an expression, a block."""
        return replace(self, scope=scope or self.scope, prefix=None, owner=None, export=None)

    def members(self, owner: SymbolIR, scope: Scope | None = None) -> Place:
        """The inside of something in this place whose members are symbols."""
        inside = replace(self.within(scope), symbol=owner.id, result=None)
        if owner.qualname.count(".") > _DEEPEST:
            return inside
        return replace(inside, prefix=f"{owner.qualname}.", owner=owner.id)


Next = list[tuple[Node, Place]]
Visit = Callable[[Draft, Node, Place], Next]


def walk(draft: Draft, root: Node, visits: Mapping[str, Visit]) -> None:
    """Visit every node from the top to the bottom of the file. ``visits`` are by node type."""
    todo: Next = [(root, Place(draft.top, draft.module, prefix=""))]
    while todo:
        node, place = todo.pop()
        todo += reversed(visits.get(node.type, children)(draft, node, place))


def children(_draft: Draft, node: Node, place: Place) -> Next:
    """The visit of everything that means nothing by itself."""
    return [(child, place) for child in node.named_children]


def nothing(_draft: Draft, _node: Node, _place: Place) -> Next:
    return []


def broken(_draft: Draft, node: Node, place: Place) -> Next:
    """In source that does not parse, a name alone can be anything, even the name of a parameter."""
    return [(child, place) for child in node.named_children if child.type != "identifier"]
