from larkspur import db, util
from larkspur.errors import NotFound


def add(conn, transfer: dict) -> None:
    db.insert(conn, "transfers", transfer)


def get(conn, transfer_id: str) -> dict:
    transfer = db.one(conn, "SELECT * FROM transfers WHERE id = ?", (transfer_id,))
    if transfer is None:
        raise NotFound(f"no transfer {transfer_id}")
    return transfer


def find(conn, account_id=None, limit=50, offset=0) -> tuple[list[dict], int]:
    sql = "SELECT * FROM transfers"
    params = ()
    if account_id:
        sql += " WHERE from_account = ? OR to_account = ?"
        params = (account_id, account_id)
    return db.page(conn, sql + " ORDER BY created_at DESC, rowid DESC", params, limit, offset)


def set_status(conn, transfer_id: str, status: str) -> None:
    db.update(conn, "transfers", transfer_id, {"status": status})


def add_hold(conn, hold: dict) -> None:
    db.insert(conn, "holds", hold)


def get_hold(conn, hold_id: str) -> dict:
    hold = db.one(conn, "SELECT * FROM holds WHERE id = ?", (hold_id,))
    if hold is None:
        raise NotFound(f"no hold {hold_id}")
    return hold


def find_holds(
    conn, account_id=None, status=None, limit=50, offset=0
) -> tuple[list[dict], int]:
    where, params = ["1 = 1"], []
    if account_id:
        where.append("account_id = ?")
        params.append(account_id)
    if status:
        where.append("status = ?")
        params.append(status)
    sql = f"SELECT * FROM holds WHERE {' AND '.join(where)} ORDER BY created_at DESC, rowid DESC"
    return db.page(conn, sql, params, limit, offset)


def extend_hold(conn, hold_id: str, expires_on: str) -> None:
    db.update(conn, "holds", hold_id, {"expires_on": expires_on})


def close_hold(conn, hold_id: str, status: str) -> None:
    db.update(conn, "holds", hold_id, {"status": status, "closed_at": util.now()})


def held(conn, account_id: str) -> int:
    return db.scalar(
        conn,
        "SELECT COALESCE(SUM(amount), 0) FROM holds WHERE account_id = ? AND status = 'active'",
        (account_id,),
    )


def lapsed(conn, day: str) -> list[dict]:
    return db.many(
        conn,
        "SELECT h.*, a.name AS account_name, a.currency"
        " FROM holds h JOIN accounts a ON a.id = h.account_id"
        " WHERE h.status = 'active' AND h.expires_on < ? ORDER BY h.expires_on, h.rowid",
        (day,),
    )
