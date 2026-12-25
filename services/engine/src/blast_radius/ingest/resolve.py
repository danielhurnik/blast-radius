"""Ties the files of a snapshot together: imports to files, calls and other uses to the symbols they mean.

Names are followed by the rules in ``parsers.records``. What cannot be followed with certainty is counted and left
out, because one wrong edge costs a reader more trust than ten missing ones.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from blast_radius.ingest.ir import MODULE, FileEdge, PackageUse, SymbolEdge, SymbolIR, symbol_id
from blast_radius.ingest.modules import STANDARD, Modules, Package
from blast_radius.ingest.parsers.records import (
    SOMETHING,
    STAR,
    Defined,
    Imported,
    Name,
    Own,
    ParsedFile,
    Site,
    Super,
    Unbound,
)
from blast_radius.ingest.parsers.scopes import LOCAL_FUNCTION

_DEFAULT = "default"
_EVERY_OBJECT = frozenset(dir(object)) | frozenset(
    "__dict__ __module__ hasOwnProperty isPrototypeOf toLocaleString toString valueOf".split()
)
_FUNCTIONS = frozenset("component function hook method".split())
_LONGEST_TRAIL = 60
"""Steps from name to name. Real code needs fewer than ten; the limit protects the call stack."""


@dataclass(slots=True)
class Resolution:
    symbol_edges: list[SymbolEdge] = field(default_factory=list)
    file_edges: list[FileEdge] = field(default_factory=list)
    packages: list[PackageUse] = field(default_factory=list)
    sites_total: int = 0
    """Calls and other uses, without those that end in a package or in the language itself."""
    sites_resolved: int = 0


@dataclass(frozen=True, slots=True)
class _Module:
    """A file of the snapshot, or a folder of Python modules."""

    path: str


@dataclass(frozen=True, slots=True)
class _Data:
    """A member without a symbol of its own: an attribute, or a method that an interface declares."""

    owner: str


_Place = str | _Module | _Data | Package
"""Where a name can lead. A plain string is the id of a symbol."""


def resolve(files: Sequence[ParsedFile], texts: Mapping[str, str]) -> Resolution:
    """``texts`` are all files of the snapshot by path, also those without a parser: code imports those too."""
    names = _Names(files, Modules(texts))
    result = Resolution()
    lines: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    imports: dict[tuple[str, str], list[tuple[int, str | None]]] = defaultdict(list)
    packages: set[tuple[str, str]] = set()
    for file in files:
        for target, line, name in names.imports(file):
            if isinstance(target, Package):
                packages.add((file.path, target.name))
            elif target != file.path:
                imports[file.path, target].append((line, name))
        for site in file.sites:
            place = names.place(file.path, site)
            if isinstance(place, Package):
                continue
            result.sites_total += 1
            if place is not None:
                result.sites_resolved += 1
                if place != site.source:
                    lines[site.source, place, site.kind].add(site.line)
    result.symbol_edges = [SymbolEdge(*edge, sorted(found)) for edge, found in sorted(lines.items())]
    for (source, target), found in sorted(imports.items()):
        whole = any(name is None for _, name in found)
        brought = [] if whole else sorted({name for _, name in found if name is not None})
        result.file_edges.append(FileEdge(source, target, brought, min(line for line, _ in found)))
    result.packages = [PackageUse(*use) for use in sorted(packages)]
    return result


class _Names:
    def __init__(self, files: Sequence[ParsedFile], modules: Modules) -> None:
        self._files = {file.path: file for file in files}
        self._symbols: dict[str, SymbolIR] = {symbol.id: symbol for file in files for symbol in file.symbols}
        self._modules = modules
        self._found: dict[tuple[str, str], _Place | None] = {}
        """What members and exports lead to, by the id or path of their owner and their name."""
        self._open: set[tuple[str, str]] = set()
        """Those that are being looked up. Whoever asks for one of them again goes in a circle."""

    # -- what the rest of the program asks for ------------------------------------------------------------------------

    def imports(self, file: ParsedFile) -> Iterator[tuple[str | Package, int, str | None]]:
        """Every file or package that an import reaches, with one of its names, or None for all of it."""
        for statement in file.imports:
            target = self._modules.find(file.path, statement.module)
            if isinstance(target, Package):
                if target != STANDARD:
                    yield target, statement.line, None
                continue
            if target is None:
                continue
            for name in statement.names or [STAR]:
                if name == STAR:
                    if not target.endswith("/"):
                        yield target, statement.line, None
                    continue
                found = self._export(target, name)
                if isinstance(found, _Module) and found.path == self._modules.below(target, name):
                    if not found.path.endswith("/"):
                        yield found.path, statement.line, None  # from package import module
                elif not target.endswith("/"):
                    yield target, statement.line, self._own_name(target, name, found)

    def place(self, path: str, site: Site) -> str | Package | None:
        """The symbol that a site uses. For an attribute that is the symbol which has it.

        ``STANDARD`` also stands for uses that are only data: an attribute of the class around it, or something in what
        a function has returned. None is a use that should lead somewhere and does not.
        """
        trail: list[str] = []
        place = self._follow(path, site.name, trail)
        if isinstance(place, _Module):
            place = self._standing_for(place)
        if isinstance(place, str | Package):
            return place
        if isinstance(place, _Data):
            if not isinstance(site.name.origin, Own) or place.owner != site.name.origin.owner:
                return place.owner
            return None if site.kind == "CALLS" else STANDARD
        if site.kind == "CALLS" or not trail:
            return None
        is_own = isinstance(site.name.origin, Own) and trail == [site.name.origin.owner]
        return STANDARD if is_own or self._symbols[trail[-1]].kind in _FUNCTIONS else trail[-1]

    def _file_of(self, symbol: str) -> ParsedFile:
        return self._files[self._symbols[symbol].file]

    def _own_name(self, target: str, name: str, found: _Place | None) -> str:
        """The name of the symbol in its own file, which knows nothing of ``default`` or ``as``."""
        is_there = isinstance(found, str) and self._symbols[found].file == target
        return self._symbols[found].name if is_there and isinstance(found, str) else name

    # -- following names ----------------------------------------------------------------------------------------------

    def _follow(self, path: str, name: Name, trail: list[str]) -> _Place | None:
        """Walk from the origin of a name along its members. ``trail`` collects the symbols on the way."""
        origin, members = name.origin, name.members
        if name == LOCAL_FUNCTION.head:
            return None  # what it returns can be anything
        place: _Place | None
        if isinstance(origin, Defined):
            place = origin.symbol
        elif isinstance(origin, Own):
            place = origin.owner
        elif isinstance(origin, Super):
            if not members:
                return None
            place = self._attribute(self._of_bases(origin.owner, members[0]), members[0], is_last=len(members) == 1)
            members = members[1:]
        elif isinstance(origin, Unbound):
            place = self._of_stars(path, origin.name)
        elif isinstance(origin, Imported):
            found = self._modules.find(path, origin.module)
            place = _Module(found) if isinstance(found, str) else found
            if isinstance(place, _Module) and origin.name is not None:
                place = self._export(place.path, origin.name)
        else:
            return None
        for position, member in enumerate(members):
            if isinstance(place, str):
                trail.append(place)
            is_last = position == len(members) - 1
            place = self._member(place, member, is_last=is_last)
            if place is None or isinstance(place, Package):
                return place
        if isinstance(place, str):
            trail.append(place)
        return place

    def _member(self, owner: _Place | None, name: str, *, is_last: bool) -> _Place | None:
        """An attribute that is not the end of a name stands for an object of its type."""
        if isinstance(owner, Package):
            return owner
        if owner is None or isinstance(owner, _Data) or name == SOMETHING:
            return None
        if isinstance(owner, _Module):
            if owner.path in self._files or owner.path.endswith("/"):
                return self._export(owner.path, name) or self._of_default(owner, name)
            return STANDARD  # a style sheet, a JSON file: there is nothing in it to follow
        return self._attribute(self._of_symbol(owner, name), name, is_last=is_last)

    def _attribute(self, found: _Place | None, name: str, *, is_last: bool) -> _Place | None:
        if isinstance(found, _Data) and not is_last:
            return self._type_of(found.owner, f"{found.owner}.{name}")
        return found

    def _of_symbol(self, owner: str, name: str) -> _Place | None:
        key = (owner, name)
        if key not in self._found:
            if key in self._open or len(self._open) > _LONGEST_TRAIL:
                return None
            self._open.add(key)
            try:
                self._found[key] = self._look_in_symbol(owner, name)
            finally:
                self._open.remove(key)
        return self._found[key]

    def _look_in_symbol(self, owner: str, name: str) -> _Place | None:
        if own := self._own_member(owner, name):
            return own
        for base in self._line(owner)[1:]:
            if isinstance(base, Package) or base is None:
                return base  # the rest of the members is out of sight
            if own := self._own_member(base, name):
                return own
        file = self._file_of(owner)
        if self._symbols[owner].kind not in ("class", "interface") and owner in file.types:
            target = self._type_of(owner, owner)
            return self._member(target, name, is_last=True) if target != owner else None
        return STANDARD if name in _EVERY_OBJECT else None

    def _own_member(self, owner: str, name: str) -> _Place | None:
        key, file = f"{owner}.{name}", self._file_of(owner)
        if key in self._symbols:
            return key
        if key in file.aliases:
            return self._follow(file.path, file.aliases[key], []) or _Data(owner)
        return _Data(owner) if key in file.types else None

    def _type_of(self, owner: str, key: str) -> _Place | None:
        file = self._file_of(owner)
        known = file.types.get(key)
        place = self._follow(file.path, known, []) if known is not None else None
        return None if isinstance(place, _Data) else place

    def _line(self, owner: str) -> list[str | Package | None]:
        """A class and all it extends, in the order in which Python asks them: a base comes after all who extend it.

        The list ends at the first base that is not in the repository. None stands for one that nobody can follow.
        """
        order: list[str | Package | None] = []
        waiting: list[tuple[str | Package | None, frozenset[str]]] = [(owner, frozenset())]
        while waiting and len(order) < _LONGEST_TRAIL:
            current, above = waiting.pop()
            if isinstance(current, str) and current in above:
                continue
            order.append(current)
            if isinstance(current, str):
                file = self._file_of(current)
                bases = [self._follow(file.path, base, []) for base in file.bases.get(current, ())]
                known = [base if isinstance(base, str | Package) else None for base in bases]
                waiting += [(base, above | {current}) for base in reversed(known)]
        last = {base: position for position, base in enumerate(order)}
        kept = [base for position, base in enumerate(order) if last[base] == position]
        # What lies outside comes last: a class of our own that has the member is the better answer.
        return [base for base in kept if isinstance(base, str)] + [base for base in kept if not isinstance(base, str)]

    def _of_bases(self, owner: str, name: str) -> _Place | None:
        bases = self._line(owner)[1:]
        for base in bases:
            if isinstance(base, Package) or base is None:
                return base
            if own := self._own_member(base, name):
                return own
        if name == "constructor":  # super() calls a constructor that is not written down
            return bases[0] if bases else None
        return STANDARD if name in _EVERY_OBJECT else None

    # -- modules ------------------------------------------------------------------------------------------------------

    def _export(self, path: str, name: str) -> _Place | None:
        """What a module has under a name."""
        key = (path, name)
        if key not in self._found:
            if key in self._open or len(self._open) > _LONGEST_TRAIL:
                return self._module_below(path, name)
            self._open.add(key)
            try:
                self._found[key] = self._look_in_module(path, name)
            finally:
                self._open.remove(key)
        return self._found[key]

    def _look_in_module(self, path: str, name: str) -> _Place | None:
        file = self._files.get(path)
        if file is None:
            # Something in a file without code, or a module in a folder.
            return self._module_below(path, name) if path.endswith("/") else STANDARD
        if name in file.exports:
            return self._follow(path, file.exports[name], [])
        if below := self._module_below(path, name):
            return below
        if name == _DEFAULT:  # `import shop from "./shop"` also works when shop.js only has `exports.sell = ...`
            return _Module(path)
        return self._of_stars(path, name)

    def _module_below(self, path: str, name: str) -> _Module | None:
        below = self._modules.below(path, name)
        return _Module(below) if below else None

    def _of_stars(self, path: str, name: str) -> _Place | None:
        """A name that a file only has through ``from x import *`` or ``export * from "./x"``, however many deep."""
        seen, waiting = {path}, [path]
        is_open = False
        while waiting:
            here = waiting.pop()
            file = self._files[here]
            if here != path:
                if name in file.exports:
                    return self._export(here, name)
                if below := self._module_below(here, name):
                    return below
            for module in reversed(file.stars):
                target = self._modules.find(here, module)
                if isinstance(target, Package):
                    is_open = True
                elif target in self._files and target not in seen:
                    seen.add(target)
                    waiting.append(target)
        return STANDARD if is_open else None  # it can only come from the package

    def _of_default(self, module: _Module, name: str) -> _Place | None:
        """``const shop = require("./shop")`` where ``module.exports`` is an object: its members are the module's."""
        default = self._default(module)
        return self._member(default, name, is_last=True) if default is not None else None

    def _default(self, module: _Module) -> _Place | None:
        file = self._files.get(module.path)
        return self._export(module.path, _DEFAULT) if file is not None and _DEFAULT in file.exports else None

    def _standing_for(self, module: _Module) -> str | Package:
        """A module that is used as a value: its default export if it has one, otherwise all of its code."""
        default = self._default(module)
        if isinstance(default, str):
            return default
        return symbol_id(module.path, MODULE) if module.path in self._files else STANDARD
