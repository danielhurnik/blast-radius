"""What becomes a symbol, and that no source code stops the parsers. Uses are in test_ingest_resolve."""

from __future__ import annotations

import time

import pytest

from blast_radius.ingest.parsers import parse
from blast_radius.ingest.parsers.records import ParsedFile

PYTHON = '''\
"""Everything about orders.

More text.
"""
from money import Money

RATE = 0.2
__all__ = ["Order", "total"]


@dataclass
class Order(Base):
    """One order."""

    lines: list[str]

    @property
    def total(self) -> Money:
        """What it costs."""
        def helper(): ...
        return helper()

    @total.setter
    def total(self, value): ...

    def _hidden(self): ...


async def total(
    orders,  # all of them
    *, rate=RATE,
) -> Money: ...


def _private(): ...
'''

TYPESCRIPT = """\
import { http } from "./http";

/** Every order. */
export interface Order { id: string }
export type Id = Order["id"];
export enum State { Open, Closed }
const LIMIT = 20;

/**
 * Lists orders.
 * @param limit how many
 */
export function useOrders(limit = LIMIT) {
  const inner = () => 1;
  return inner();
}

export const api = {
  list() { return http.get(); },
  open: async (id: Id) => http.get(id),
  limit: LIMIT,
};

export class Store {
  #cache = new Map();
  private load() {}
  get(id: Id) { return this.#cache.get(id); }
}

export const Table = ({ rows }: Props) => <table>{rows}</table>;
export default function () { return <Table rows={[]} />; }
"""


def shown(file: ParsedFile) -> list[tuple[str, str, int, int, bool]]:
    return [(s.qualname, s.kind, s.start_line, s.end_line, s.exported) for s in file.symbols[1:]]


def test_symbols_of_a_python_file() -> None:
    file = parse("shop/orders.py", "python", PYTHON.encode())
    assert not file.has_error
    assert shown(file) == [
        ("RATE", "constant", 7, 7, False),  # __all__ does not name it
        ("Order", "class", 11, 26, True),
        ("Order.total", "method", 17, 21, True),
        ("Order.total", "method", 23, 24, True),
        ("Order._hidden", "method", 26, 26, False),
        ("total", "function", 29, 32, True),
        ("_private", "function", 35, 35, False),
    ]
    module, _, order, first, second, *_ = file.symbols
    assert (module.qualname, module.name, module.doc) == ("<module>", "orders", "Everything about orders.")
    assert (order.doc, first.doc) == ("One order.", "What it costs.")
    assert (first.id, second.id) == ("shop/orders.py::Order.total", "shop/orders.py::Order.total#23")
    assert (first.parent, order.parent) == (order.id, None)


def test_symbols_of_a_typescript_file() -> None:
    file = parse("orders.tsx", "tsx", TYPESCRIPT.encode())
    assert not file.has_error
    assert [(name, kind, exported) for name, kind, _, _, exported in shown(file)] == [
        ("Order", "interface", True),
        ("Id", "type", True),
        ("State", "enum", True),
        ("LIMIT", "constant", False),
        ("useOrders", "hook", True),
        ("api", "constant", True),
        ("api.list", "method", True),
        ("api.open", "method", True),
        ("Store", "class", True),
        ("Store.load", "method", False),
        ("Store.get", "method", True),
        ("Table", "component", True),
        ("default", "component", True),
    ]
    by_name = {symbol.qualname: symbol for symbol in file.symbols}
    assert by_name["useOrders"].doc == "Lists orders."
    assert by_name["useOrders"].signature == "function useOrders(limit = LIMIT)"
    assert (by_name["useOrders"].start_line, by_name["useOrders"].end_line) == (13, 16)


@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "tsx"])
@pytest.mark.parametrize("source", [b"", b"\n\n", b"\xff\xfe\x00", b"\xef\xbb\xbf", "ž = 'š'".encode(), b"\r\n x"])
def test_odd_files_still_have_their_module(language: str, source: bytes) -> None:
    file = parse("a", language, source)
    assert file.symbols[0].qualname == "<module>"


def test_what_stands_around_a_syntax_error_is_kept() -> None:
    file = parse("a.py", "python", b"def one(): ...\n\ndef (:\n\ndef two(): ...\n")
    assert file.has_error
    assert {"one", "two"} <= {symbol.name for symbol in file.symbols}


@pytest.mark.parametrize(
    ("language", "source"),
    [
        ("python", "(" * 20_000),
        ("python", "x = " + "[" * 20_000 + "]" * 20_000),
        ("python", "".join(f"{' ' * depth}class C:\n" for depth in range(300))),
        ("python", "a" + ".b()" * 20_000),
        ("python", "x = " + " + ".join(["a"] * 20_000)),
        ("python", "a = b = " * 10_000 + "1"),
        ("typescript", "f(" * 10_000),
        ("typescript", "a?" * 10_000),
        ("typescript", "x = " + "{a:" * 5_000 + "1" + "}" * 5_000),
        ("typescript", "a" + ".b()" * 20_000),
        ("tsx", "<a>" * 10_000),
        ("typescript", "namespace A {" * 3_000 + "}" * 3_000),
    ],
    ids=lambda value: value[:12] if len(value) < 20_000 else "…" + value[-12:],
)
def test_source_made_to_exhaust_a_parser_ends(language: str, source: str) -> None:
    begin = time.thread_time()
    parse("a", language, source.encode())
    assert time.thread_time() - begin < 5


def test_the_same_source_gives_the_same_facts() -> None:
    assert parse("a.py", "python", PYTHON.encode()) == parse("a.py", "python", PYTHON.encode())
