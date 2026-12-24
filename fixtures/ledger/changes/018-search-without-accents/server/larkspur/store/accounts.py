from larkspur import db, util
from larkspur.errors import NotFound

SYSTEM_NAMES = {"fees": "Fees", "clearing": "Clearing", "fx": "Conversion", "cash": "Bank"}


def get(conn, account_id: str) -> dict:
    account = db.one(conn, "SELECT * FROM accounts WHERE id = ?", (account_id,))
    if account is None:
        raise NotFound(f"no account {account_id}")
    return account


def _plain(text: str | None) -> str:
    return util.fold(text or "").casefold()


def find(
    conn, kind=None, status=None, q=None, limit=50, offset=0
) -> tuple[list[dict], int]:
    where, params = ["1 = 1"], []
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if status:
        where.append("status = ?")
        params.append(status)
    if q:
        # LIKE knows only the case of ASCII letters and nothing about accents
        conn.create_function("plain", 1, _plain, deterministic=True)
        columns = ("name", "owner_email", "merchant_ref")
        where.append("(" + " OR ".join(f"instr(plain({c}), ?)" for c in columns) + ")")
        params += [_plain(q)] * len(columns)
    sql = f"SELECT * FROM accounts WHERE {' AND '.join(where)} ORDER BY created_at DESC, rowid DESC"
    return db.page(conn, sql, params, limit, offset)


def add(conn, account: dict) -> None:
    db.insert(conn, "accounts", account)


def set_status(conn, account_id: str, status: str) -> None:
    db.update(conn, "accounts", account_id, {"status": status})


def system(conn, kind: str, currency: str) -> dict:
    account_id = f"sys_{kind}_{currency.lower()}"
    if db.scalar(conn, "SELECT 1 FROM accounts WHERE id = ?", (account_id,)) is None:
        add(
            conn,
            {
                "id": account_id,
                "name": f"{SYSTEM_NAMES[kind]} {currency}",
                "kind": kind,
                "currency": currency,
                "created_at": util.now(),
            },
        )
    return get(conn, account_id)
