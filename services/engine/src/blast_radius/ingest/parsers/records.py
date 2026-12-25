"""What a parser says about one file. Names are not looked up in other files yet: that needs all of them.

A ``Name`` says where its first part comes from and which members follow::

    from larkspur import money
    money.round_minor(5)            Name(Imported("larkspur", "money"), ("round_minor",))
    self.store.get(5)               Name(Own("shop.py::Shop"), ("store", "get"))

Calls inside a name are not written down: ``Shop().sell``, ``shop.sell`` after ``shop = Shop()`` and ``shop.sell`` of
a parameter ``shop: Shop`` are all ``Shop`` and ``sell``. A name is followed from member to member:

1. The member ``m`` of a module is ``exports["m"]``, or a module below it, or an export of one of its ``stars``. After
   ``from . import m`` in an ``__init__.py``, ``exports["m"]`` leads back to itself: then the module below is meant.
2. The member ``m`` of a symbol ``S`` is the symbol ``S.m``, or what ``aliases["S.m"]`` names, or something of the type
   ``types["S.m"]``, or the member ``m`` of one of the ``bases`` of ``S``. All of these are ids of symbols with a dot
   and the member behind them, even where ``S`` ends with its line. A private ``#m`` keeps its sign, and is no ``m``.
3. A symbol that has no such member has the members of ``types["S"]``: a constant those of its value, a function those
   of its result.
4. A JavaScript module that is itself called or used as a value stands for its ``default`` export.
5. The member ``?`` is something that came out of the name in front of it: an element, or what a call has returned. If
   the name starts in a package, it is the package's. Otherwise nobody can follow it.

A name that leads into a package or a builtin stays there with all of its members. A name that ends at the type of an
attribute ends at data, and does not use the type.

These tables can lead in circles, because source code can.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from blast_radius.ingest.ir import SymbolIR

BUILTINS = "builtins"
"""The module that everything comes from that the language or its platform brings along: ``list``, ``document``."""

STAR = "*"
SOMETHING = "?"
"""``setOpen`` after ``const [open, setOpen] = useState(false)`` is ``useState`` and this. So it is still known that it
comes from a package."""


@dataclass(frozen=True, slots=True)
class Defined:
    """A symbol of the same file. The symbol of the module itself stands for a variable that is no symbol."""

    symbol: str


@dataclass(frozen=True, slots=True)
class Imported:
    """What an import brought in. ``module`` is as written, with its leading dots."""

    module: str
    name: str | None = None
    """None for the module itself: ``import money``, ``import * as money from "./money"``."""


@dataclass(frozen=True, slots=True)
class Own:
    """``self``, ``cls`` or ``this``: the class or object that the code stands in, or one derived from it."""

    owner: str


@dataclass(frozen=True, slots=True)
class Super:
    """``super``: the member is looked up in the bases of ``owner``."""

    owner: str


@dataclass(frozen=True, slots=True)
class Unbound:
    """A name that this file does not explain. It comes from one of the ``stars``, or from nowhere."""

    name: str


Origin = Defined | Imported | Own | Super | Unbound


@dataclass(frozen=True, slots=True)
class Name:
    """A dotted name."""

    origin: Origin | None
    """None when only the running program knows, as for ``shops[0].sell()`` or a parameter without a type."""
    members: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Import:
    """One import statement, wherever in the file it stands."""

    module: str
    names: tuple[str, ...]
    """As the other module calls them. Empty for the whole module, ``*`` for all of its names."""
    line: int


@dataclass(frozen=True, slots=True)
class Site:
    """One place where ``source`` uses something that is not its own.

    Every call is here, except calls of what the language brings along and of functions inside the same symbol. When
    the ``origin`` of a call is None, nobody can follow it, but it belongs to the total. Uses that are not calls are
    only here when their origin is known. Many of them end at a member that is no symbol, because it is data.
    """

    source: str
    kind: Literal["CALLS", "REFERENCES"]
    name: Name
    line: int


@dataclass(slots=True)
class ParsedFile:
    path: str
    language: str
    loc: int
    has_error: bool = False
    """There is something in the file that the grammar does not understand. What was found around it is kept."""
    symbols: list[SymbolIR] = field(default_factory=list)
    """The first one is the module. Parents come before their members."""
    imports: list[Import] = field(default_factory=list)
    exports: dict[str, Name] = field(default_factory=dict)
    """What other files get when they ask this one for a name. In Python that is every name at the top level."""
    stars: list[str] = field(default_factory=list)
    """Modules whose names all belong to this one too: ``from x import *``, ``export * from "./x"``."""
    bases: dict[str, list[Name]] = field(default_factory=dict)
    """Class or interface to what it extends, in order. An origin of None is a base that is computed."""
    aliases: dict[str, Name] = field(default_factory=dict)
    """Members that are another name for something: ``http = { get }`` has ``client.ts::http.get`` in here. Also those
    whose symbol has its line in the id: ``client.ts::Http.#send`` is ``client.ts::Http.send#12``."""
    types: dict[str, Name] = field(default_factory=dict)
    """What a constant or attribute holds and what a function returns, where the file says it. The keys are symbol ids,
    and for attributes the id of the class with the name of the attribute: ``shop.py::Shop.store``."""
    sites: list[Site] = field(default_factory=list)
    """In the order of their lines."""
