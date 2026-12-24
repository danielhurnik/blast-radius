from larkspur import util
from larkspur.services import batches, holds, notify, statements
from larkspur.store import users as user_store


def expire_holds(conn, config, day: str) -> str:
    expired = holds.expire_due(conn, day, "job:expire-holds")
    if expired:
        rows = [[hold["account_name"], (hold["amount"], hold["currency"])] for hold in expired]
        notify.send(conn, "holds_expired", "clerk", count=len(expired), holds=rows)
    return f"{len(expired)} holds expired"


def close_statements(conn, config, day: str) -> str:
    if not day.endswith("-01"):
        return "not the first of the month"
    period = util.prev_period(day)
    count = statements.close_month(conn, config, period, "job:close-statements")
    return f"{count} statements closed for {period}"


def prune_sessions(conn, config, day: str) -> str:
    return f"{user_store.prune_sessions(conn)} sessions removed"


def make_batches(conn, config, day: str) -> str:
    if util.weekday(day) not in config.get("payouts.batch_weekdays"):
        return "no batches on this weekday"
    built = []
    for currency in config.get("payouts.batch_currencies"):
        batch = batches.build(conn, currency, day, "job:build-payout-batches")
        if batch:
            built.append(f"{currency} {batch['payout_count']}")
    return ", ".join(built) or "nothing to pay out"
