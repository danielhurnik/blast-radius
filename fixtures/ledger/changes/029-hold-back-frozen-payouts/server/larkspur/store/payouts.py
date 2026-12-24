from larkspur import db, util
from larkspur.errors import NotFound

# A payout the way the API returns it, with the name of the seller.
_WITH_ACCOUNT = (
    "SELECT p.*, a.name AS account_name FROM payouts p JOIN accounts a ON a.id = p.account_id"
)


def add(conn, payout: dict) -> None:
    db.insert(conn, "payouts", payout)


def get(conn, payout_id: str) -> dict:
    row = db.one(conn, f"{_WITH_ACCOUNT} WHERE p.id = ?", (payout_id,))
    if row is None:
        raise NotFound(f"no payout {payout_id}")
    return row


def find(conn, status=None, account_id=None, q=None, limit=50, offset=0) -> tuple[list[dict], int]:
    where, params = ["1 = 1"], []
    if status:
        where.append("p.status = ?")
        params.append(status)
    if account_id:
        where.append("p.account_id = ?")
        params.append(account_id)
    if q:
        where.append("instr(p.reference, ?)")
        params.append(util.norm_ref(q))
    sql = (
        f"{_WITH_ACCOUNT} WHERE {' AND '.join(where)}"
        " ORDER BY p.created_at DESC, p.rowid DESC"
    )
    return db.page(conn, sql, params, limit, offset)


def patch(conn, payout_id: str, **values) -> dict:
    db.update(conn, "payouts", payout_id, {**values, "updated_at": util.now()})
    return get(conn, payout_id)


def by_reference(conn, reference: str) -> dict | None:
    return db.one(conn, "SELECT * FROM payouts WHERE reference = ?", (reference,))


def sent_with_amount(conn, amount: int, currency: str, since: str) -> list[dict]:
    return db.many(
        conn,
        "SELECT * FROM payouts WHERE status = 'sent' AND payout_amount = ?"
        " AND target_currency = ? AND updated_at >= ? ORDER BY updated_at, rowid",
        (amount, currency, since),
    )


def waiting(conn, currency: str) -> list[dict]:
    # Not "= 'open'": the last payout of an account that was closed since still has to go out.
    return db.many(
        conn,
        f"{_WITH_ACCOUNT} WHERE p.status = 'approved' AND p.batch_id IS NULL"
        " AND p.target_currency = ? AND a.status <> 'frozen' ORDER BY p.created_at, p.rowid",
        (currency,),
    )


def in_batch(conn, batch_id: str) -> list[dict]:
    return db.many(
        conn,
        f"{_WITH_ACCOUNT} WHERE p.batch_id = ? ORDER BY p.created_at, p.rowid",
        (batch_id,),
    )


def add_batch(conn, batch: dict) -> None:
    db.insert(conn, "payout_batches", batch)


def get_batch(conn, batch_id: str) -> dict:
    row = db.one(conn, "SELECT * FROM payout_batches WHERE id = ?", (batch_id,))
    if row is None:
        raise NotFound(f"no payout batch {batch_id}")
    return row


def batches(conn, limit=50, offset=0) -> tuple[list[dict], int]:
    sql = "SELECT * FROM payout_batches ORDER BY created_at DESC, rowid DESC"
    return db.page(conn, sql, (), limit, offset)


def patch_batch(conn, batch_id: str, **values) -> dict:
    db.update(conn, "payout_batches", batch_id, values)
    return get_batch(conn, batch_id)
