from larkspur import db
from larkspur.errors import NotFound


def add_entry(conn, entry, lines):
    db.insert(conn, "journal_entries", entry)
    for ln in lines:
        db.insert(conn, "postings", {
            "entry_id": entry["id"], "account_id": ln["account_id"],
            "amount": ln["amount"], "currency": ln["currency"],
        })


def _attach(conn, rows):
    if not rows:
        return rows
    by_id = {e["id"]: e for e in rows}
    for e in rows:
        e["postings"], e["reversed_by"] = [], None
    marks = ",".join("?" * len(by_id))
    sql = f"""SELECT p.entry_id, p.account_id, a.name AS account_name, p.amount, p.currency
              FROM postings p JOIN accounts a ON a.id = p.account_id
              WHERE p.entry_id IN ({marks}) ORDER BY p.id"""
    for p in db.many(conn, sql, tuple(by_id)):
        by_id[p.pop("entry_id")]["postings"].append(p)
    q = f"SELECT id, ref FROM journal_entries WHERE kind = 'reversal' AND ref IN ({marks})"
    for r in db.many(conn, q, tuple(by_id)):
        by_id[r["ref"]]["reversed_by"] = r["id"]
    return rows


def get_entry(conn, entry_id):
    e = db.one(conn, "SELECT * FROM journal_entries WHERE id = ?", (entry_id,))
    if e is None:
        raise NotFound(f"no journal entry {entry_id}")
    return _attach(conn, [e])[0]


def reversal_of(conn, entry_id):
    q = "SELECT * FROM journal_entries WHERE kind = 'reversal' AND ref = ?"
    return db.one(conn, q, (entry_id,))


def entries(conn, start=None, end=None, account_id=None, kind=None, limit=50, offset=0):
    q, args = "SELECT * FROM journal_entries WHERE 1 = 1", []
    if start:
        q += " AND entry_date >= ?"
        args.append(start)
    if end:
        q += " AND entry_date <= ?"
        args.append(end)
    if account_id:
        q += " AND id IN (SELECT entry_id FROM postings WHERE account_id = ?)"
        args.append(account_id)
    if kind:
        q += " AND kind = ?"
        args.append(kind)
    rows, n = db.page(conn, q + " ORDER BY entry_date DESC, rowid DESC", args, limit, offset)
    return _attach(conn, rows), n


def bal(conn, account_id, before=None):
    q = "SELECT COALESCE(SUM(p.amount), 0) FROM postings p"
    if before is None:
        return db.scalar(conn, q + " WHERE p.account_id = ?", (account_id,))
    q += " JOIN journal_entries e ON e.id = p.entry_id WHERE p.account_id = ? AND e.entry_date < ?"
    return db.scalar(conn, q, (account_id, before))


# end is the first day that is no longer wanted, as in util.month_bounds
def lines(conn, account_id, start=None, end=None):
    q = """SELECT e.id AS entry_id, e.entry_date AS date, e.kind, e.memo, e.ref, p.amount
           FROM postings p JOIN journal_entries e ON e.id = p.entry_id WHERE p.account_id = ?"""
    args = [account_id]
    if start:
        q += " AND e.entry_date >= ?"
        args.append(start)
    if end:
        q += " AND e.entry_date < ?"
        args.append(end)
    return db.many(conn, q + " ORDER BY e.entry_date, p.id", args)
