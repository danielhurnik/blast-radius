import csv
import io

from larkspur import db, money, util
from larkspur.errors import Conflict
from larkspur.services import activity, fx, webhooks
from larkspur.store import accounts as account_store
from larkspur.store import journal as journal_store


def format_amount(amt, ccy, mark):
    unit = money.minor_units(ccy)
    sign = "-" if amt < 0 else ""
    whole, rest = divmod(abs(amt), unit)
    if unit == 1:
        return f"{sign}{whole}"
    return f"{sign}{whole}{mark}{rest:0{len(str(unit)) - 1}d}"


def _sales(conn, account_id, start, end):
    q = """SELECT COUNT(*) AS n, COALESCE(SUM(amount), 0) AS gross, COALESCE(SUM(fee), 0) AS fees
           FROM transfers WHERE to_account = ? AND status = 'posted'
           AND created_at >= ? AND created_at < ?"""
    return db.one(conn, q, (account_id, start, end))


def _payout_fees(conn, account_id, start, end):
    q = """SELECT COALESCE(SUM(fee), 0) FROM payouts WHERE account_id = ?
           AND status NOT IN ('cancelled', 'failed') AND created_at >= ? AND created_at < ?"""
    return db.scalar(conn, q, (account_id, start, end))


def _equivalent(conn, base, ccy, amt, day):
    if ccy == base:
        return None
    try:
        rate = fx.get_rate(conn, base, ccy, day)
        back = fx.get_rate(conn, ccy, base, day)
    except Conflict:
        return None
    return {"currency": base, "amount": fx.convert(amt, back, ccy, base), "rate": str(rate)}


def _is_closed(conn, account_id, period):
    q = "SELECT 1 FROM statements WHERE account_id = ? AND period = ?"
    return db.scalar(conn, q, (account_id, period)) is not None


def build(conn, config, account_id, period):
    acc = account_store.get(conn, account_id)
    start, end = util.month_bounds(period)
    ccy = acc["currency"]
    opening = bal = journal_store.bal(conn, account_id, before=start)
    credits = debits = 0
    lines = []
    for ln in journal_store.lines(conn, account_id, start, end):
        amt = ln["amount"]
        bal += amt
        if amt > 0:
            credits += amt
        else:
            debits -= amt
        lines.append({"date": ln["date"], "kind": ln["kind"], "memo": ln["memo"],
                      "ref": ln["ref"], "amount": amt, "balance": bal})
    sales = _sales(conn, account_id, start, end)
    n, gross = sales["n"], sales["gross"]
    base = config.get("ledger.base_currency")
    return {
        "account_id": account_id, "account_name": acc["name"], "currency": ccy, "period": period,
        "closed": _is_closed(conn, account_id, period),
        "opening": opening, "closing": bal, "credits": credits, "debits": debits,
        "fees": sales["fees"] + _payout_fees(conn, account_id, start, end),
        "sales_count": n, "average_sale": money.round_minor(gross, n) if n else 0,
        "equivalent": _equivalent(conn, base, ccy, bal, util.add_days(end, -1)),
        "lines": lines,
    }


def close_month(conn, config, period, actor):
    q = """SELECT id FROM accounts WHERE kind = 'seller'
           AND id NOT IN (SELECT account_id FROM statements WHERE period = ?) ORDER BY id"""
    rows = db.many(conn, q, (period,))
    for row in rows:
        stmt = build(conn, config, row["id"], period)
        sid = util.new_id("st")
        totals = {k: stmt[k] for k in ("opening", "closing", "credits", "debits", "fees")}
        db.insert(conn, "statements", {"id": sid, "account_id": row["id"], "period": period,
                                       **totals, "created_at": util.now()})
        activity.record(conn, actor, "statement.closed", "statement", sid,
                        account_id=row["id"], period=period)
        webhooks.emit(conn, "statement.ready", stmt)
    return len(rows)


def closed(conn, account_id):
    q = "SELECT * FROM statements WHERE account_id = ? ORDER BY period DESC"
    return db.many(conn, q, (account_id,))


def to_csv(stmt, delimiter, mark):
    def fmt(amt):
        return format_amount(amt, stmt["currency"], mark)

    start, end = util.month_bounds(stmt["period"])
    out = io.StringIO()
    w = csv.writer(out, delimiter=delimiter, lineterminator="\n")
    w.writerow(["date", "kind", "memo", "ref", "amount", "balance"])
    w.writerow([start, "opening", "", "", "", fmt(stmt["opening"])])
    for ln in stmt["lines"]:
        w.writerow([ln["date"], ln["kind"], ln["memo"], ln["ref"] or "",
                    fmt(ln["amount"]), fmt(ln["balance"])])
    w.writerow([util.add_days(end, -1), "closing", "", "", "", fmt(stmt["closing"])])
    return out.getvalue()
