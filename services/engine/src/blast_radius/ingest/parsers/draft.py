"""A ``ParsedFile`` while it is put together. The visits note here what they see, in any order."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import PurePosixPath
from typing import Literal, NamedTuple

from tree_sitter import Node

from blast_radius.ingest.ir import MODULE, SymbolIR, symbol_id
from blast_radius.ingest.parsers.records import (
    BUILTINS,
    SOMETHING,
    Defined,
    Import,
    Imported,
    Name,
    Own,
    ParsedFile,
    Site,
    Super,
    Unbound,
)
from blast_radius.ingest.parsers.scopes import TYPE, UNKNOWN, By, Expression, Scope, Value, evaluate
from blast_radius.models.domain import SymbolKind

Kind = Literal["CALLS", "REFERENCES"]
_LONGEST_TEXT = 300


class _Noted(NamedTuple):
    """An expression that is looked up at the end, and what its value is for."""

    key: str
    expression: Expression
    scope: Scope


class _Use(NamedTuple):
    source: str
    kind: Kind
    expression: Expression
    scope: Scope
    line: int


class Draft:
    def __init__(self, file: ParsedFile, source: bytes, builtins: Collection[str] | None) -> None:
        """``builtins`` are the names that need no import. With None, that is every name the file does not explain."""
        self.file = file
        self.source = source
        self.symbols: dict[str, SymbolIR] = {}
        self.top = Scope("module")
        self.values = Scope("module")
        """What constants, attributes and functions hold or return, under the keys of ``ParsedFile.types``."""
        self.public: set[str] = set()
        """Names at the top level that are meant for other files."""
        self.comment: Node | None = None
        """The last comment so far. JavaScript has its documentation in there."""
        self._builtins = builtins
        self._overloaded: dict[str, str] = {}
        self._modules: set[str] = set()
        self._assigned: list[_Noted] = []
        self._exports: list[_Noted] = []
        self._bases: list[_Noted] = []
        self._uses: list[_Use] = []
        path = PurePosixPath(file.path)
        name = path.parent.name if path.stem in ("__init__", "index") and path.parent.name else path.stem
        self.module = self.define(MODULE, "module", (1, max(file.loc, 1)), name=name)

    # -- taking notes -----------------------------------------------------------------------------------------------

    def define(
        self,
        qualname: str,
        kind: SymbolKind,
        lines: tuple[int, int],
        *,
        name: str = "",
        signature: str = "",
        doc: str = "",
        private: bool = False,
        parent: str | None = None,
        overload: bool = False,
    ) -> str:
        """Add a symbol and get its id.

        The second one with a name gets its line added, such as a property's setter, and so does every ``#sell``. An
        ``overload`` is one symbol with the next definition of its name, and the last of them describes it, because
        that one has the code. Only members can be ``private``: at the top level ``public`` decides.
        """
        first, last = lines
        symbol = self._overloaded.pop(qualname, "")
        if symbol:
            known = self.symbols[symbol]
            known.end_line, known.signature, known.doc = last, one_line(signature), one_line(doc) or known.doc
        else:
            plain = qualname.replace("#", "")  # in JavaScript, #sell and sell are two members of a class
            symbol = symbol_id(self.file.path, plain)
            if symbol in self.symbols or plain != qualname:
                symbol = f"{symbol}#{first}"
            member = f"{parent}.{qualname.rpartition('.')[2]}"
            if parent is not None and member != symbol and member not in self.symbols:
                self.values.bind(member, Expression(Name(Defined(symbol))), By.DEFINITION)
        if symbol not in self.symbols:  # a third one on the same line is taken for the second
            self.symbols[symbol] = SymbolIR(
                id=symbol,
                file=self.file.path,
                name=name or plain.rpartition(".")[2],
                qualname=plain,
                kind=kind,
                start_line=first,
                end_line=last,
                signature=one_line(signature),
                doc=one_line(doc),
                exported=not private,
                parent=parent,
            )
        if overload:
            self._overloaded[qualname] = symbol
        return symbol

    def document(self, symbol: str, doc: str) -> None:
        self.symbols[symbol].doc = one_line(doc)

    def add_import(self, module: str, names: tuple[str, ...], line: int) -> None:
        self.file.imports.append(Import(module, names, line))
        self._modules.add(module)

    def use(self, source: str, kind: Kind, expression: Expression, scope: Scope, line: int) -> None:
        self._uses.append(_Use(source, kind, expression, scope, line))

    def bind(self, name: str, value: Expression, by: By, scope: Scope, home: Scope) -> None:
        """Give a variable of ``home`` a value that stands in ``scope``."""
        symbol = symbol_id(self.file.path, name)
        if home is self.top and symbol in self.symbols:
            self.values.bind(symbol, value, by, scope)
        else:
            home.bind(name, value, by, scope)

    def assign(self, name: str, value: Expression, scope: Scope) -> None:
        """The same for JavaScript's ``shop = ...``, where the declaration of ``shop`` can still follow."""
        self._assigned.append(_Noted(name, value, scope))

    def export(self, name: str, expression: Expression) -> None:
        """Let other files have something under a name. The first meaning counts that the file explains."""
        self._exports.append(_Noted(name, expression, self.top))

    def extend(self, symbol: str, base: Expression, scope: Scope) -> None:
        self._bases.append(_Noted(symbol, base, scope))

    # -- looking up -------------------------------------------------------------------------------------------------

    def finish(self) -> ParsedFile:
        """Look every name up, now that all are known."""
        file = self.file
        file.symbols = list(self.symbols.values())
        for symbol in file.symbols:
            if symbol.parent is not None:
                symbol.exported = symbol.exported and self.symbols[symbol.parent].exported
            else:
                symbol.exported = symbol.name in self.public and symbol.id != self.module
        for variable, value, scope in self._assigned:
            if home := scope.find(variable):
                self.bind(variable, value, By.VALUE, scope, home)
        for key in self.values.names:
            name, result = self._value(Expression(key), self.values)
            if name.origin is not None:
                (file.types if result or key in self.symbols else file.aliases)[key] = name
        for export in self._exports:
            name, _ = self._value(export.expression, export.scope)
            head = export.expression.head
            if name.origin is not None and (isinstance(head, Name) or head in self.top):
                file.exports.setdefault(export.key, name)
        for base in self._bases:
            name, result = self._value(base.expression, base.scope)
            file.bases.setdefault(base.key, []).append(Name(None) if result else name)
        file.sites = sorted(filter(None, map(self._site, self._uses)), key=lambda site: site.line)
        return file

    def _value(self, expression: Expression, scope: Scope) -> Value:
        name, result = evaluate(expression, scope)
        origin, members = name.origin, name.members
        if isinstance(origin, Unbound) and (self._builtins is None or origin.name in self._builtins):
            origin = Imported(BUILTINS, origin.name.removeprefix(TYPE))
        elif isinstance(origin, Imported) and origin.name is None:
            # After ``import a.b``, the name ``a.b.c`` is the member ``c`` of the module ``a.b``.
            while members and (module := f"{origin.module}.{members[0]}") in self._modules:
                origin, members = Imported(module), members[1:]
        elif members and origin == Defined(self.module):
            origin = None  # a variable of the module that has no symbol, such as one of a loop
        name = Name(origin, members)
        return Value(UNKNOWN if SOMETHING in members and _is_built_in(name) else name, result)

    def _site(self, use: _Use) -> Site | None:
        name, result = self._value(use.expression, use.scope)
        if use.kind == "REFERENCES" and (result or name.origin is None or SOMETHING in name.members):
            return None
        if result:  # it calls what another call has returned
            return Site(use.source, "CALLS", UNKNOWN, use.line)
        return Site(use.source, use.kind, name, use.line) if self._matters(use, name) else None

    def _matters(self, use: _Use, name: Name) -> bool:
        """False for what the language brings along, and for what a symbol or a class does with itself."""
        origin, members = name.origin, name.members
        if _is_built_in(name):
            return False
        if isinstance(origin, Super):
            return bool(members)
        if isinstance(origin, Own) and use.kind == "REFERENCES" and len(members) < 2:
            key = ".".join((origin.owner, *members))
            if key in self.values and key not in self.symbols:
                name, result = self._value(Expression(key), self.values)
                return isinstance(name.origin, Defined) and not result  # else it is data of its own
        return name != Name(Defined(use.source))


def _is_built_in(name: Name) -> bool:
    return isinstance(name.origin, Imported) and name.origin.module == BUILTINS


def one_line(text: str) -> str:
    """The text without line breaks, and not longer than somebody wants to read in a list."""
    short = " ".join(text[: 4 * _LONGEST_TEXT].split())
    return short if len(short) <= _LONGEST_TEXT else short[: _LONGEST_TEXT - 1] + "…"
