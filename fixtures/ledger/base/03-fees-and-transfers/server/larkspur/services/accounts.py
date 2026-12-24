from larkspur import util, validate
from larkspur.errors import Conflict
from larkspur.services import activity
from larkspur.store import accounts as account_store
from larkspur.store import journal as journal_store
from larkspur.store import transfers as transfer_store

DEBIT_NORMAL = ("cash",)
LIMITED = ("seller", "buyer")

# the other kinds are created by the ledger itself
OPENABLE = ("seller", "buyer", "cash")


def open_account(conn, data: dict, actor: str) -> dict:
    account = {
        "id": util.new_id("acc"),
        "name": validate.text(data, "name"),
        "kind": validate.choice(data, "kind", OPENABLE),
        "currency": validate.currency(data),
        "owner_email": validate.email(data, "owner_email", required=False),
        "merchant_ref": validate.text(data, "merchant_ref", required=False, max_len=60),
        "status": "open",
        "created_at": util.now(),
    }
    account_store.add(conn, account)
    activity.record(
        conn,
        actor,
        "account.opened",
        "account",
        account["id"],
        name=account["name"],
        kind=account["kind"],
        currency=account["currency"],
    )
    return with_balances(conn, account)


def describe(conn, account_id: str) -> dict:
    return with_balances(conn, account_store.get(conn, account_id))


def with_balances(conn, account: dict) -> dict:
    return {**account, "balances": balances(conn, account)}


def balances(conn, account: dict) -> dict:
    ledger = journal_store.bal(conn, account["id"])
    if account["kind"] in DEBIT_NORMAL:
        ledger = -ledger
    held = transfer_store.held(conn, account["id"])
    return {"ledger": ledger, "held": held, "available": ledger - held}


def ensure_available(conn, account: dict, amount: int) -> None:
    if account["kind"] not in LIMITED:
        return
    if balances(conn, account)["available"] < amount:
        raise Conflict(
            f"{account['name']} does not have enough available", code="insufficient_funds"
        )


def change_status(conn, account_id: str, status: str, actor: str) -> dict:
    account = account_store.get(conn, account_id)
    previous = account["status"]
    if status == previous:
        return with_balances(conn, account)
    if status == "closed":
        current = balances(conn, account)
        if current["ledger"] != 0:
            raise Conflict("only an account with a zero balance can be closed")
        if current["held"]:
            raise Conflict("the account still has active holds")
    account_store.set_status(conn, account_id, status)
    activity.record(
        conn, actor, "account.status_changed", "account", account_id, old=previous, new=status
    )
    return describe(conn, account_id)
