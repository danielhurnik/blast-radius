"""What a name means, by the rule that Python and JavaScript share: the innermost scope that binds it decides.

A name can be bound further down than it is used, so nothing is looked up before the whole file was read. Until then
a use is an ``Expression``. A variable stands for its value when all its assignments agree, and for its declared type
when it has one. Everything else is unknown, which hides outer names just as well.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Literal, NamedTuple

from blast_radius.ingest.parsers.records import BUILTINS, Imported, Name, Unbound

CALL = "()"
_DEEPEST = 100
"""Scopes in one another that still see each other. A file can nest them a hundred thousand times to make every look
at a name take that many steps."""
TYPE = ":"
"""``type Order`` and ``const Order`` can stand side by side, so in TypeScript a type is bound and looked up with this
in front of its name. What is both, like a class, is bound twice."""
LONGEST_NAME = 30
"""Steps of an expression that are looked at. Every call in ``a().b().c()`` is a use, so a chain without an end would
take forever."""
MOST_VALUES = 20
"""``a or b or c`` and so on. What can be more than this many things can be anything."""
_LONGEST_TRAIL = 40
"""``a = b``, ``b = c`` and so on. Real code never gets there; the limit protects the call stack."""


@dataclass(frozen=True, slots=True)
class Expression:
    """What is done to a name, without arguments: ``shop(1).sell`` is ``shop``, a call and the member ``sell``."""

    head: str | Name
    steps: tuple[str, ...] = ()

    def then(self, *steps: str) -> Expression:
        return Expression(self.head, self.steps + steps) if len(self.steps) < LONGEST_NAME else RUNTIME


UNKNOWN = Name(None)
RUNTIME = Expression(UNKNOWN)
"""Something that only the running program knows."""

NOTHING = Expression(Name(Imported(BUILTINS, "None")))
"""``None``, ``null`` and ``undefined``. A variable that is sometimes empty still stands for its other values."""

LOCAL_CLASS = Expression(Name(Imported(BUILTINS, "<class>")))
LOCAL_FUNCTION = Expression(Name(Imported(BUILTINS, "<function>")))
"""What a function defines inside of itself is part of it, so its uses matter to nobody else. But what a local function
returns can come from anywhere."""


class By(IntEnum):
    """How a name got its meaning. When there are several, the first of these counts."""

    DEFINITION = 0
    IMPORT = 1
    ANNOTATION = 2
    VALUE = 3


class Binding(NamedTuple):
    expression: Expression
    by: By
    scope: Scope
    """Where the expression stands."""


class Value(NamedTuple):
    name: Name
    result: bool = False
    """The name has to be called to get this value, as for ``shop`` after ``shop = Shop()``."""


ScopeKind = Literal["module", "class", "function", "block", "condition"]
"""A ``condition`` is a type: ``T extends (infer U)[] ? U : never``."""


class Scope:
    __slots__ = ("_bindings", "_depth", "_elsewhere", "_values", "kind", "parent")

    def __init__(self, kind: ScopeKind, parent: Scope | None = None) -> None:
        self.kind = kind
        depth = parent._depth + 1 if parent is not None else 0
        self.parent = parent if depth <= _DEEPEST else None
        self._depth: int = depth if depth <= _DEEPEST else 0
        self._bindings: dict[str, list[Binding]] = {}
        self._elsewhere: dict[str, Scope] = {}
        self._values: dict[str, Value] = {}

    def __contains__(self, name: str) -> bool:
        return name in self._bindings

    @property
    def names(self) -> list[str]:
        return list(self._bindings)

    def bind(self, name: str, expression: Expression, by: By = By.VALUE, scope: Scope | None = None) -> None:
        """``scope`` is where the expression stands, if that is another place."""
        home = self.home(name)
        home._bindings.setdefault(name, []).append(Binding(expression, by, scope or self))

    def refer(self, name: str, home: Scope) -> None:
        """``global`` and ``nonlocal``: from now on the name belongs to the other scope."""
        self._elsewhere[name] = home

    def home(self, name: str) -> Scope:
        """The scope that gets the name when it is bound here."""
        return self._elsewhere.get(name, self)

    def first(self, name: str) -> Expression | None:
        """What a name was bound to first. This is safe to ask while the file is still being read."""
        home = self.find(name)
        return home._bindings[name][0].expression if home else None

    def find(self, name: str) -> Scope | None:
        """The scope that decides. Names in the body of a class are not visible from its methods."""
        scope: Scope | None = self
        while scope is not None:
            scope = scope._elsewhere.get(name, scope)
            if name in scope and (scope is self or scope.kind != "class"):
                return scope
            scope = scope.parent
        return None

    def value(self, name: str, trail: int = 0) -> Value:
        """What a name stands for that this very scope binds."""
        if name not in self._values:
            self._values[name] = Value(UNKNOWN)  # the answer if ``x = x.next()`` asks for itself
            self._values[name] = _agreed(self._bindings[name], trail)
        return self._values[name]


def evaluate(expression: Expression, scope: Scope, trail: int = 0) -> Value:
    if isinstance(expression.head, Name):
        name, result = expression.head, False
    elif home := scope.find(expression.head):
        name, result = home.value(expression.head, trail)
    else:
        name, result = Name(Unbound(expression.head)), False
    if not expression.steps:
        return Value(name, result)
    members = (*name.members, *(step for step in expression.steps if step != CALL))
    if len(members) > LONGEST_NAME or (name == LOCAL_FUNCTION.head and (result or expression.steps[1:])):
        return Value(UNKNOWN)
    return Value(Name(name.origin, members), expression.steps[-1] == CALL)


def _agreed(bindings: list[Binding], trail: int) -> Value:
    if trail > _LONGEST_TRAIL:
        return Value(UNKNOWN)
    strongest = min(binding.by for binding in bindings)
    candidates = [binding for binding in bindings if binding.by == strongest]
    if strongest != By.VALUE:
        return evaluate(candidates[0].expression, candidates[0].scope, trail + 1)
    values = {
        evaluate(binding.expression, binding.scope, trail + 1)
        for binding in candidates
        if binding.expression != NOTHING
    }
    return values.pop() if len(values) == 1 else Value(UNKNOWN)
