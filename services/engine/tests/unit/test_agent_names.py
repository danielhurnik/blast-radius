"""What counts as the name of something in the code, and what is just English."""

from __future__ import annotations

import pytest

from blast_radius.agent.names import Name, names_in


def certain(text: str) -> list[str]:
    return [name.text for name in names_in(text) if name.is_certain]


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        # In backticks
        ("Change `round_minor` to round half up.", ["round_minor"]),
        ("Change `roundMinor` as well.", ["roundMinor"]),
        ("Show it in `DataTable`.", ["DataTable"]),
        ("Raise `MAX_HOPS`.", ["MAX_HOPS"]),
        ("Call `refresh()` afterwards.", ["refresh"]),
        ("Call `apply_fee(amount, plan)` first.", ["apply_fee"]),
        ("Call `.roundMinor()` on it.", ["roundMinor"]),
        ("Read `payouts.fx_markup_bps`.", ["payouts.fx_markup_bps"]),
        ("Change `Payout.amount_minor` and `Payout.net`.", ["Payout.amount_minor", "Payout.net"]),
        ("Change `Repo::book` and `Repo#settle`.", ["Repo::book", "Repo#settle"]),
        ("Render `<DataTable rows={rows} />`.", ["DataTable"]),
        ("Move `server/larkspur/money.py`.", ["server/larkspur/money.py"]),
        # Said to be code by the words around it
        ("Change the `compute` function.", ["compute"]),
        ("Change the function `compute`.", ["compute"]),
        ("Add a column named `markup`.", ["markup"]),
        ("The DataTable component shows it.", ["DataTable"]),
        ("Change the 'apply_fee' function, and the \"PayoutBatch\" class.", ["apply_fee", "PayoutBatch"]),
        # In plain text, by shape
        ("Change round_minor and roundMinor.", ["round_minor", "roundMinor"]),
        ("Then useApi() loads it.", ["useApi"]),
        ("Change fees.compute first.", ["fees.compute"]),
        ("See config/base.yaml, money.py, and docs/api.md.", ["config/base.yaml", "money.py", "docs/api.md"]),
        ("It is in docs/účetní-závěrka.md.", ["docs/účetní-závěrka.md"]),
        ("Change 'server/money.py' only.", ["server/money.py"]),
        ("The seller's fee_plan and the buyers' total.", ["fee_plan"]),
        ("Since the '90s the fee_plan hasn't changed.", ["fee_plan"]),
    ],
)
def test_these_are_names(sentence: str, expected: list[str]) -> None:
    assert certain(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "Round half up, e.g. 0.005 becomes 0.01, i.e. one cent; see 1.2.3 and v2.0.",
        "The file(s) and page(s) for U.S. dollars and/or euros, at 9 a.m. in CI/CD.",
        "Don't change the seller's half-even rule, it's well-known and up-to-date.",
        "Keep the total within +/-1 cent, 24/7, for O(n) items and f(x) = 2x.",
        "This is _very_ important, and __this__ too.",
        "Buyers pay with PayPal on an iPhone, eBay or macOS, and sellers export from QuickBooks.",
        "It is written in JavaScript and TypeScript with Node.js, not Vue.js.",
        "Keep the TypeScript interface and the GraphQL field as they are.",
        "Write to first_last@example.com or see https://example.com/fees?mode=half_up#max_fee and www.example.com/a_b.",
        "It runs on larkspur.com and api.larkspur.io.",
        "Allow `api.larkspur.com`, and take it from deno.land/x or `deno.land/x`.",
        "The total is wrong.The fee is right.",
        "The names use snake_case here, camelCase there and UPPER_CASE for constants.",
        "Change the value from 'pending' to 'on_hold', and the text to \"paid_out by bank_transfer\".",
        # In backticks
        "Set the status to `paid` or `half-up`, never to `null`, `None` or `true`.",
        "Press `Save` and look at the `Payouts` page.",
        "Use the `GET` method and the `CSV` column.",
        "Keep `amount * rate` and `if (total < 0)` as they are.",
        "Match `src/**/*.ts`, `{name}.json`, `<id>_report.csv`, `*-config.json` and `test_*.py`.",
        "Copy `.env.example`, keep `--color-accent` and `.btn-primary`, run `expire-holds`.",
        "It takes `O(n log n)` steps.",
        "Compare with `status == \"not_a_name\"` and `key = 'also_not_a_name'`.",
        "",
        "`",
        "``",
    ],
)
def test_these_are_not(sentence: str) -> None:
    assert certain(sentence) == []


@pytest.mark.parametrize(
    "sentence",
    [
        "Use `Decimal.quantize` with `ROUND_HALF_UP` and not `round()`.",
        "Use `Math.trunc`, `toFixed(2)`, `.toFixed(2)`, `useMemo` or `Intl.NumberFormat`.",
        "Start it with `asyncio.create_task`, log with `logging.handlers.QueueHandler`.",
        'Compare with `datetime.now(timezone.utc)`, use `ZoneInfo("Europe/Prague")`, `uuid4()` and `create_task()`.',
        "Pass `timeZone` and `dateStyle` to `Intl.DateTimeFormat`, or use `Temporal.ZonedDateTime`.",
        "`Math.fround` and `crypto.randomUUID()` are in no list, but what they belong to is.",
        "Set `aria`, `onClick` and `className`, read `e.target.value` and `process.env.NODE_ENV`.",
        "Add `NOT NULL`, `COALESCE(rate, 0)` and `strftime('%Y', day)`.",
        "Read `response.json()`, `request.json`, `flask.Request.json` and response.json.",
        "Call `super().__init__()` and return `NotImplemented`.",
        "Test it with `pytest.raises` and `pytest.approx`, or with `expect(total).toBeCloseTo(2)`.",
    ],
)
def test_what_a_language_brings_along_needs_no_definition(sentence: str) -> None:
    assert certain(sentence) == []


def test_what_could_be_english_or_part_of_the_language_stays_open() -> None:
    names = names_in(
        "`Save` calls `compute` and `round()`. GitHub is no class, PayoutsPage may be one, 'on_hold' a value."
    )
    assert [name.text for name in names] == ["Save", "compute", "round", "GitHub", "PayoutsPage", "on_hold"]
    assert not any(name.is_certain for name in names)


def test_a_word_is_certain_if_one_of_its_uses_is() -> None:
    compute = Name("compute", ("compute",))
    assert names_in("Read `compute`, then change the `compute` function.") == [compute]
    assert names_in("Change the `compute` function, then read `compute`.") == [compute]


def test_only_the_telling_parts_of_a_dotted_name_have_to_exist() -> None:
    # `money` could be a module or a local variable, and so could `self`.
    names = {name.text: name for name in names_in("`money.round_minor`, `self.fee_plan.compute`, `PayoutBatch.settle`")}
    assert names["money.round_minor"].parts == ("round_minor",)
    assert names["money.round_minor"].owner == "money"
    assert names["self.fee_plan.compute"].parts == ("fee_plan", "compute")
    assert names["PayoutBatch.settle"].parts == ("PayoutBatch", "settle")


@pytest.mark.parametrize(
    "written",
    [
        "server/larkspur/money.py",
        "./server/larkspur/money.py",
        "/server/larkspur/money.py",
        "server\\larkspur\\money.py",
        "server/larkspur/money.py:42",
        "server/larkspur/money.py#L10-L20",
    ],
)
def test_a_path_is_recognised_however_it_is_written(written: str) -> None:
    expected = [Name("server/larkspur/money.py", ("server/larkspur/money.py",), is_path=True)]
    assert names_in(f"Change `{written}` now.") == expected
    assert names_in(f"Change {written}, then test.") == expected


@pytest.mark.parametrize("sentence", ["Change money.py::round_minor.", "Change `money.py::round_minor`."])
def test_a_file_and_a_symbol_written_together_are_two_names(sentence: str) -> None:
    assert certain(sentence) == ["money.py", "round_minor"]


def test_every_name_is_listed_once_and_in_order() -> None:
    assert certain("`b_two`, `a_one`, `b_two` and b_two()") == ["b_two", "a_one"]
