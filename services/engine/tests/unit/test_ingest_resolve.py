"""Which edges come out of source code. Every test is a small repository, given as text."""

from __future__ import annotations

import pytest

from blast_radius.ingest.filenames import CODE, language
from blast_radius.ingest.parsers import parse
from blast_radius.ingest.resolve import Resolution, resolve


def look(files: dict[str, str]) -> Resolution:
    parsed = [parse(path, language(path), text.encode()) for path, text in files.items() if language(path) in CODE]
    return resolve(parsed, files)


def edges(files: dict[str, str], kind: str = "CALLS") -> set[tuple[str, str]]:
    return {(edge.source, edge.target) for edge in look(files).symbol_edges if edge.kind == kind}


def imports(files: dict[str, str]) -> set[tuple[str, str, tuple[str, ...]]]:
    return {(edge.source, edge.target, tuple(edge.names)) for edge in look(files).file_edges}


def packages(files: dict[str, str]) -> set[tuple[str, str]]:
    return {(use.file, use.package) for use in look(files).packages}


MONEY = "def round_minor(value):\n    return int(value)\n"


# -- Python: from an import to a file -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("statement", "call"),
    [
        ("from shop.money import round_minor", "round_minor(1)"),
        ("from shop.money import round_minor as cents", "cents(1)"),
        ("from shop import money", "money.round_minor(1)"),
        ("import shop.money", "shop.money.round_minor(1)"),
        ("import shop.money as m", "m.round_minor(1)"),
        ("from .money import round_minor", "round_minor(1)"),
        ("from . import money", "money.round_minor(1)"),
        ("from .money import *", "round_minor(1)"),
    ],
)
@pytest.mark.parametrize("root", ["", "src/", "services/api/"])
def test_every_way_to_import_leads_to_the_same_function(root: str, statement: str, call: str) -> None:
    files = {
        f"{root}shop/__init__.py": "",
        f"{root}shop/money.py": MONEY,
        f"{root}shop/till.py": f"{statement}\n\ndef total():\n    return {call}\n",
    }
    assert edges(files) == {(f"{root}shop/till.py::total", f"{root}shop/money.py::round_minor")}
    names = () if "from" not in statement or statement.endswith(("money", "*")) else ("round_minor",)
    assert imports(files) == {(f"{root}shop/till.py", f"{root}shop/money.py", names)}


def test_a_name_is_followed_through_the_package_that_passes_it_on() -> None:
    files = {
        "shop/__init__.py": "from .api import sell\n",
        "shop/api.py": "from ._impl import sell as sell\n",
        "shop/_impl.py": "def sell(): ...\n",
        "run.py": "import shop\nshop.sell()\n",
    }
    assert ("run.py::<module>", "shop/_impl.py::sell") in edges(files)
    assert ("run.py", "shop/__init__.py", ()) in imports(files)


def test_a_module_wins_over_nothing_when_the_package_imports_itself() -> None:
    files = {
        "shop/__init__.py": "from . import money\nfrom .money import round_minor\n",
        "shop/money.py": MONEY,
        "run.py": "from shop import money, round_minor\nmoney.round_minor(1)\nround_minor(2)\n",
    }
    (edge,) = [edge for edge in look(files).symbol_edges if edge.source == "run.py::<module>"]
    assert (edge.target, edge.lines) == ("shop/money.py::round_minor", [2, 3])


def test_imports_that_go_in_a_circle_end() -> None:
    files = {
        "a.py": "from b import thing\nfrom c import *\nthing()\n",
        "b.py": "from a import thing\n",
        "c.py": "from a import *\n",
    }
    result = look(files)
    assert result.symbol_edges == []
    assert (result.sites_total, result.sites_resolved) == (1, 0)


def test_the_same_name_in_two_files_is_only_linked_where_the_import_says() -> None:
    files = {
        "a.py": "def save(): ...\n",
        "b.py": "def save(): ...\n",
        "one.py": "from b import save\nsave()\n",
        "two.py": "def go(store):\n    store.save()\n    save()\n",
    }
    assert edges(files) == {("one.py::<module>", "b.py::save")}


@pytest.mark.parametrize(
    "body",
    [
        "def total(round_minor):\n    return round_minor(1)\n",
        "def total():\n    round_minor = pick()\n    return round_minor(1)\n",
        "def total(items):\n    return [round_minor(1) for round_minor in items]\n",
        "def total():\n    def round_minor(x): ...\n    return round_minor(1)\n",
    ],
)
def test_a_local_name_hides_the_import(body: str) -> None:
    assert edges({"money.py": MONEY, "till.py": f"from money import round_minor\n{body}"}) == set()


def test_a_fallback_import_uses_the_first_one() -> None:
    files = {
        "fast.py": "def dumps(): ...\n",
        "slow.py": "def dumps(): ...\n",
        "run.py": "try:\n    from fast import dumps\nexcept ImportError:\n    from slow import dumps\ndumps()\n",
    }
    assert edges(files) == {("run.py::<module>", "fast.py::dumps")}
    assert {target for _, target, _ in imports(files)} == {"fast.py", "slow.py"}


def test_a_file_named_like_a_standard_module_is_not_what_others_import() -> None:
    files = {
        "shop/__init__.py": "",
        "shop/json.py": "def dumps(): ...\n",
        "shop/api.py": "import json\njson.dumps({})\n",
    }
    result = look(files)
    assert (result.symbol_edges, result.file_edges, result.packages) == ([], [], [])


def test_a_package_from_outside_is_noted_and_not_missed() -> None:
    files = {"app.py": "import yaml\nfrom fastapi.routing import APIRouter\nyaml.safe_load('')\nAPIRouter().get('/')\n"}
    result = look(files)
    assert packages(files) == {("app.py", "yaml"), ("app.py", "fastapi")}
    assert result.sites_total == 0


def test_a_script_in_another_folder_is_not_taken_for_a_package() -> None:
    files = {"tools/yaml.py": "def load(): ...\n", "shop/api.py": "import yaml\nyaml.load()\n"}
    assert edges(files) == set()
    assert packages(files) == {("shop/api.py", "yaml")}
    assert packages({"examples/celery/run.py": "from celery import Celery\n"}) == {("examples/celery/run.py", "celery")}


def test_a_module_that_is_missing_here_is_no_package() -> None:
    files = {"shop/__init__.py": "", "shop/a.py": "from shop.generated import x\nfrom .other import y\nx()\ny()\n"}
    result = look(files)
    assert (result.packages, result.file_edges) == ([], [])
    assert (result.sites_total, result.sites_resolved) == (2, 0)


def test_tests_can_import_their_neighbours_by_name() -> None:
    files = {
        "tests/__init__.py": "",
        "tests/helpers.py": "def client(): ...\n",
        "tests/test_api.py": "import helpers\nhelpers.client()\n",
    }
    assert edges(files) == {("tests/test_api.py::<module>", "tests/helpers.py::client")}


# -- Python: from a name to a symbol --------------------------------------------------------------------------------


def test_a_method_is_found_through_self_a_base_class_and_a_type() -> None:
    files = {
        "base.py": "class Store:\n    def save(self): ...\n    def load(self): ...\n",
        "shop.py": (
            "from base import Store\n"
            "class Shop(Store):\n"
            "    def load(self):\n"
            "        super().load()\n"
            "        self.save()\n"
            "class Till:\n"
            "    def __init__(self, shop: Shop):\n"
            "        self.shop = shop\n"
            "    def close(self):\n"
            "        self.shop.load()\n"
            "        self.shop.save()\n"
        ),
    }
    assert edges(files) == {
        ("shop.py::Shop.load", "base.py::Store.load"),
        ("shop.py::Shop.load", "base.py::Store.save"),
        ("shop.py::Till.close", "shop.py::Shop.load"),
        ("shop.py::Till.close", "base.py::Store.save"),
    }
    assert ("shop.py::Shop", "base.py::Store") in edges(files, "REFERENCES")


def test_a_diamond_of_classes_is_searched_in_the_order_of_python() -> None:
    source = (
        "class Top:\n    def go(self): ...\n"
        "class Left(Top): ...\n"
        "class Right(Top):\n    def go(self): ...\n"
        "class Both(Left, Right): ...\n"
        "def run(both: Both):\n    both.go()\n"
    )
    assert edges({"a.py": source}) == {("a.py::run", "a.py::Right.go")}


def test_the_methods_of_a_base_class_from_a_package_are_not_missed() -> None:
    source = (
        "from unittest import TestCase\nclass T(TestCase):\n    def test(self):\n        self.assertTrue(self.go())\n"
    )
    result = look({"a.py": source})
    assert (result.sites_total, result.symbol_edges) == (0, [])


def test_an_unknown_method_is_counted_and_not_guessed() -> None:
    source = "class Shop:\n    def sell(self): ...\ndef run(shop: Shop, other):\n    shop.buy()\n    other.sell()\n"
    result = look({"a.py": source})
    assert (result.sites_total, result.sites_resolved) == (3, 1)  # the annotation is the one that is known
    assert edges({"a.py": source}) == set()


def test_reading_an_attribute_uses_its_class_and_not_the_type_of_the_attribute() -> None:
    files = {
        "a.py": "class Money: ...\nclass Order:\n    total: Money\n",
        "b.py": "from a import Order\ndef show(order: Order):\n    return order.total\n",
    }
    assert {target for source, target in edges(files, "REFERENCES") if source == "b.py::show"} == {"a.py::Order"}


def test_what_a_function_returned_is_not_a_use_of_the_function() -> None:
    files = {"a.py": "def find(): ...\n", "b.py": "from a import find\ndef show():\n    return find().total\n"}
    assert edges(files, "REFERENCES") == set()
    assert edges(files) == {("b.py::show", "a.py::find")}


def test_classes_that_extend_each_other_end() -> None:
    source = "class A(B):\n    def go(self):\n        self.missing()\nclass B(A): ...\nclass C(C): ...\nC().go()\n"
    assert edges({"a.py": source}) == {("a.py::<module>", "a.py::C")}


# -- JavaScript and TypeScript --------------------------------------------------------------------------------------

SELL = "export function sell() {}\n"


@pytest.mark.parametrize(
    ("target", "specifier"),
    [
        ("lib/shop.ts", "./lib/shop"),
        ("lib/shop.ts", "./lib/shop.js"),
        ("lib/shop.tsx", "./lib/shop.js"),
        ("lib/shop/index.ts", "./lib/shop"),
        ("lib/shop.mts", "./lib/shop.mjs"),
        ("lib/shop.js", "./lib/shop.js"),
        ("lib/shop.d.ts", "./lib/shop"),
    ],
)
def test_a_path_without_its_real_ending_is_found(target: str, specifier: str) -> None:
    files = {target: SELL, "app.ts": f'import {{ sell }} from "{specifier}";\nsell();\n'}
    assert edges(files) == {("app.ts::<module>", f"{target}::sell")}
    assert imports(files) == {("app.ts", target, ("sell",))}


def test_a_barrel_passes_names_on() -> None:
    files = {
        "ui/index.ts": 'export * from "./table";\nexport { default as Dialog } from "./Dialog";\n',
        "ui/table.tsx": "export function Table() { return <table /> }\n",
        "ui/Dialog.tsx": "export default function Dialog() { return <div /> }\n",
        "page.tsx": 'import { Table, Dialog } from "./ui";\nexport const Page = () => <Dialog><Table /></Dialog>;\n',
    }
    assert edges(files, "REFERENCES") == {
        ("page.tsx::Page", "ui/table.tsx::Table"),
        ("page.tsx::Page", "ui/Dialog.tsx::Dialog"),
    }
    assert imports(files) == {
        ("page.tsx", "ui/index.ts", ("Dialog", "Table")),
        ("ui/index.ts", "ui/table.tsx", ()),
        ("ui/index.ts", "ui/Dialog.tsx", ("Dialog",)),
    }


def test_a_default_import_carries_the_name_that_the_symbol_has_at_home() -> None:
    files = {
        "Table.tsx": "export default function DataTable() { return <table /> }\n",
        "page.tsx": 'import Grid from "./Table";\nexport const Page = () => <Grid />;\n',
    }
    assert imports(files) == {("page.tsx", "Table.tsx", ("DataTable",))}
    assert edges(files, "REFERENCES") == {("page.tsx::Page", "Table.tsx::DataTable")}


def test_paths_of_the_nearest_configuration_are_followed() -> None:
    files = {
        "web/tsconfig.json": '{ "references": [{ "path": "./tsconfig.app.json" }] }',
        "web/tsconfig.app.json": '{ "extends": "./base" }',
        "web/base.json": (
            '{\n  // where "@/" points\n  "compilerOptions": { "baseUrl": ".", /* here */ "paths": {\n'
            '    "@/*": ["src/*"],\n    "@/api/*": ["src/generated/*", "src/api/*"],\n  }, }\n}'
        ),
        "web/src/shop.ts": SELL,
        "web/src/api/client.ts": "export const http = { get() {} };\n",
        "web/src/app/page.ts": (
            'import { sell } from "@/shop";\nimport { http } from "@/api/client";\n'
            'import { sell as again } from "src/shop";\nsell();\nhttp.get();\nagain();\n'
        ),
    }
    assert edges(files) == {
        ("web/src/app/page.ts::<module>", "web/src/shop.ts::sell"),
        ("web/src/app/page.ts::<module>", "web/src/api/client.ts::http.get"),
    }
    assert packages(files) == set()


@pytest.mark.parametrize(
    "broken", ["{", "[]", '{"compilerOptions": 3}', '{"compilerOptions": {"paths": [1]}}', "[" * 9999]
)
def test_a_broken_configuration_is_no_reason_to_stop(broken: str) -> None:
    files = {
        "tsconfig.json": broken,
        "package.json": broken,
        "a.ts": SELL,
        "b.ts": 'import { sell } from "./a";\nsell();',
    }
    assert edges(files) == {("b.ts::<module>", "a.ts::sell")}


def test_a_package_of_the_same_repository_leads_to_its_source() -> None:
    files = {
        "package.json": (
            '{ "name": "hono", "exports": { ".": "./dist/index.js", "./ws": { "import": "./dist/ws/index.js" } } }'
        ),
        "src/index.ts": SELL,
        "src/ws/index.ts": "export const open = () => 1;\n",
        "src/cookie.ts": "export const eat = () => 1;\n",
        "adapters/bun.ts": (
            'import { sell } from "hono";\nimport { open } from "hono/ws";\nimport { eat } from "hono/cookie";\n'
            'import { nothing } from "hono/missing";\nimport React from "react";\nsell(); open(); eat();\n'
        ),
    }
    assert {target for _, target in edges(files)} == {
        "src/index.ts::sell",
        "src/ws/index.ts::open",
        "src/cookie.ts::eat",
    }
    assert packages(files) == {("adapters/bun.ts", "react")}


def test_require_reaches_what_module_exports_has() -> None:
    files = {
        "shop.js": "function sell() {}\nmodule.exports = { sell, buy() {} };\n",
        "one.js": 'const shop = require("./shop");\nshop.sell();\nshop.buy();\n',
        "two.js": 'const { sell } = require("./shop");\nsell();\n',
        "three.js": 'import shop from "./shop";\nshop.sell();\n',
    }
    assert edges(files) == {
        ("one.js::<module>", "shop.js::sell"),
        ("one.js::<module>", "shop.js::buy"),
        ("two.js::<module>", "shop.js::sell"),
        ("three.js::<module>", "shop.js::sell"),
    }


def test_a_function_that_an_interface_declares_leads_to_the_interface() -> None:
    files = {
        "i18n.ts": (
            "export interface I18n { t: (key: string) => string }\nexport function useI18n(): I18n { return x }\n"
        ),
        "page.ts": ('import { useI18n } from "./i18n";\nexport function Page() { const { t } = useI18n(); t("a"); }\n'),
    }
    assert edges(files) == {("page.ts::Page", "i18n.ts::useI18n"), ("page.ts::Page", "i18n.ts::I18n")}


def test_super_without_a_constructor_leads_to_the_class() -> None:
    source = "class A {}\nclass B extends A { constructor() { super(); } }\n"
    assert edges({"a.ts": source}) == {("a.ts::B.constructor", "a.ts::A")}


def test_files_without_code_can_be_imported_and_hide_nothing() -> None:
    files = {
        "theme.css": "a {}",
        "words.json": "{}",
        "a.ts": (
            'import "./theme.css";\nimport words from "./words.json";\nimport url from "./theme.css?url";\n'
            'words.get("a");\n'
        ),
    }
    assert {target for _, target, _ in imports(files)} == {"theme.css", "words.json"}
    assert look(files).sites_total == 0


def test_modules_of_the_platform_are_neither_packages_nor_missing() -> None:
    files = {"a.ts": 'import { join } from "path";\nimport fs from "node:fs/promises";\njoin("a"); fs.readFile("b");\n'}
    result = look(files)
    assert (result.packages, result.sites_total) == ([], 0)


# -- the whole ------------------------------------------------------------------------------------------------------


def test_a_repository_cannot_lead_out_of_itself() -> None:
    files = {
        "a.ts": 'import { x } from "../../../../etc/passwd";\nx();\n',
        "a.py": "from ....etc import passwd\npasswd()\n",
        "tsconfig.json": '{ "compilerOptions": { "baseUrl": "../..", "paths": { "*": ["../../*"] } } }',
        "x::y.py": "def go(): ...\ngo()\n",
    }
    assert look(files).file_edges == []
    assert edges(files) == {("x::y.py::<module>", "x::y.py::go")}


def test_a_chain_without_an_end_does_not_break_the_program() -> None:
    files = {f"m{n}.py": f"from m{n + 1} import thing\nthing()\n" for n in range(2000)}
    files["m2000.py"] = "def thing(): ...\n"
    assert ("m1999.py::<module>", "m2000.py::thing") in edges(files)


def test_hundreds_of_files_that_pass_on_each_other_take_no_time() -> None:
    names = [f"m{n}" for n in range(60)]
    everything = "".join(f"from {name} import *\n" for name in names)
    result = look({f"{name}.py": everything + "missing()\n" for name in names})
    assert (result.sites_total, result.sites_resolved) == (60, 0)


def test_the_order_of_the_files_changes_nothing() -> None:
    files = {
        "a.py": "from b import *\nfrom c import *\ndef one(): two()\n",
        "b.py": "from c import *\ndef two(): three()\n",
        "c.py": "from a import *\ndef three(): one()\n",
    }
    there, back = look(files), look(dict(reversed(files.items())))
    assert there == back
    assert len(there.symbol_edges) == 3
