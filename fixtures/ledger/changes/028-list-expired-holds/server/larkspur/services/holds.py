from larkspur import util, validate
from larkspur.errors import Conflict, Invalid
from larkspur.services import accounts, activity, journal
from larkspur.store import accounts as account_store
from larkspur.store import transfers as transfer_store


def place(conn, config, data: dict, actor: str) -> dict:
    account = account_store.get(conn, validate.text(data, "account_id"))
    amount = validate.amount(data)
    reason = validate.text(data, "reason")
    days = validate.integer(
        data,
        "days",
        minimum=1,
        maximum=config.get("holds.max_days"),
        default=config.get("holds.default_days"),
    )
    if account["status"] == "closed":
        raise Conflict(f"{account['name']} is closed", code="account_closed")
    accounts.ensure_available(conn, account, amount)
    hold = {
        "id": util.new_id("hold"),
        "account_id": account["id"],
        "amount": amount,
        "reason": reason,
        "status": "active",
        "expires_on": util.add_days(util.today(), days),
        "created_by": actor,
        "created_at": util.now(),
        "closed_at": None,
    }
    transfer_store.add_hold(conn, hold)
    activity.record(
        conn, actor, "hold.placed", "hold", hold["id"], account_id=account["id"], amount=amount
    )
    return hold


def _active(conn, hold_id: str) -> dict:
    hold = transfer_store.get_hold(conn, hold_id)
    if hold["status"] != "active":
        raise Conflict(f"the hold is already {hold['status']}")
    return hold


def extend(conn, config, hold_id: str, data: dict, actor: str) -> dict:
    hold = _active(conn, hold_id)
    max_days = config.get("holds.max_days")
    days = validate.integer(data, "days", minimum=1, maximum=max_days)
    expires_on = util.add_days(hold["expires_on"], days)
    latest = util.add_days(util.today(), max_days)
    if expires_on > latest:
        raise Invalid(f"the hold can be extended to {latest} at most", field="days")
    transfer_store.extend_hold(conn, hold_id, expires_on)
    activity.record(
        conn, actor, "hold.extended", "hold", hold_id, old=hold["expires_on"], new=expires_on
    )
    return transfer_store.get_hold(conn, hold_id)


def _close(conn, hold: dict, status: str, actor: str, **detail) -> dict:
    transfer_store.close_hold(conn, hold["id"], status)
    activity.record(
        conn, actor, f"hold.{status}", "hold", hold["id"], amount=hold["amount"], **detail
    )
    return transfer_store.get_hold(conn, hold["id"])


def release(conn, hold_id: str, actor: str) -> dict:
    return _close(conn, _active(conn, hold_id), "released", actor)


def capture(conn, hold_id: str, to_account: str, actor: str) -> dict:
    hold = _active(conn, hold_id)
    source = account_store.get(conn, hold["account_id"])
    target = account_store.get(conn, to_account)
    if target["id"] == source["id"]:
        raise Invalid("choose another account", field="to_account")
    if target["currency"] != source["currency"]:
        raise Invalid("both accounts must have the same currency", field="to_account")
    lines = [(source["id"], -hold["amount"]), (target["id"], hold["amount"])]
    journal.post(conn, "transfer", lines, hold["reason"], actor, ref=hold_id)
    return _close(conn, hold, "captured", actor, to_account=target["id"])


def expire_due(conn, day: str, actor: str) -> list[dict]:
    """Return the holds that were expired, each with account_name and currency."""
    lapsed = transfer_store.lapsed(conn, day)
    for hold in lapsed:
        hold.update(_close(conn, hold, "expired", actor))
    return lapsed
