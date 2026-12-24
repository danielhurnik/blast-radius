"""Posting to the journal.

Amounts are signed: positive is a credit, negative is a debit. A seller's balance is therefore the
plain sum of the postings, and an entry is balanced when each of its currencies sums to zero.
"""

from collections import defaultdict

from larkspur import util
from larkspur.errors import Conflict, Invalid
from larkspur.store import accounts as account_store
from larkspur.store import journal as journal_store


def validate(lines: list[dict]) -> None:
    if len(lines) < 2:
        raise Invalid("an entry needs at least two postings", field="postings")
    sums = defaultdict(int)
    for line in lines:
        if line["amount"] == 0:
            raise Invalid("a posting cannot be zero", field="postings")
        sums[line["currency"]] += line["amount"]
    off = [currency for currency, total in sums.items() if total != 0]
    if off:
        raise Invalid(
            f"postings in {', '.join(sorted(off))} do not sum to zero",
            field="postings",
            code="unbalanced",
        )


def _check_open(account: dict, amount: int, kind: str) -> None:
    if account["status"] == "closed":
        raise Conflict(f"{account['name']} is closed", code="account_closed")
    # a reversal has to get through, otherwise a mistake on a frozen account could not be undone
    if account["status"] == "frozen" and amount < 0 and kind != "reversal":
        raise Conflict(f"{account['name']} is frozen", code="account_frozen")


def post(
    conn,
    kind: str,
    lines: list[tuple[str, int]],
    memo: str,
    actor: str,
    ref: str | None = None,
    day: str | None = None,
) -> dict:
    postings = []
    for account_id, amount in lines:
        account = account_store.get(conn, account_id)
        _check_open(account, amount, kind)
        postings.append(
            {"account_id": account_id, "amount": amount, "currency": account["currency"]}
        )
    validate(postings)
    entry = {
        "id": util.new_id("je"),
        "entry_date": day or util.today(),
        "kind": kind,
        "memo": memo,
        "ref": ref,
        "created_by": actor,
        "created_at": util.now(),
    }
    journal_store.add_entry(conn, entry, postings)
    return journal_store.get_entry(conn, entry["id"])


def reverse(conn, entry_id: str, actor: str, memo: str | None = None) -> dict:
    original = journal_store.get_entry(conn, entry_id)
    if journal_store.reversal_of(conn, entry_id) is not None:
        raise Conflict(f"entry {entry_id} has already been reversed")
    mirror = [(line["account_id"], -line["amount"]) for line in original["postings"]]
    return post(conn, "reversal", mirror, memo or f"Reversal of {entry_id}", actor, ref=entry_id)
