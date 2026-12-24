import csv
import hashlib
import io
import re

from larkspur import db, money, util
from larkspur.errors import Conflict, Invalid, NotFound
from larkspur.services import activity, batches, notify, payouts
from larkspur.store import payouts as payout_store

HEADER = ["date", "amount", "currency", "reference", "counterparty"]
OPEN = ("mismatch", "suggested", "unmatched")

# Everything but content_hash, which only serves to recognise a file.
_FILES = """SELECT id, filename, line_count, matched_count, uploaded_by, created_at
            FROM bank_files"""

# A line the way the API returns it, with the reference of the payout it points to.
_LINES = """SELECT l.*, p.reference AS payout_reference
            FROM bank_lines l LEFT JOIN payouts p ON p.id = l.payout_id"""


def _day(s):
    m = re.fullmatch(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", s)
    if m:
        s = f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    return util.add_days(s, 0)


def parse(text):
    # Some banks start the file with a byte order mark.
    rd = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), delimiter=";")
    head = [c.strip().lower() for c in next(rd, [])]
    if head != HEADER:
        raise Invalid(f"line 1: expected the header {';'.join(HEADER)}", field="content")
    out = []
    for row in rd:
        n = rd.line_num
        cells = [c.strip() for c in row]
        if not any(cells):
            continue
        if len(cells) != len(HEADER):
            raise Invalid(f"line {n}: expected {len(HEADER)} columns", field="content")
        day, amt, ccy, ref, party = cells
        try:
            booked = _day(day)
        except ValueError:
            raise Invalid(f"line {n}: {day} is not a date", field="content") from None
        try:
            ccy = ccy.upper()
            amt = money.parse_amount(amt, ccy)
        except Invalid as exc:
            raise Invalid(f"line {n}: {exc.message}", field="content") from None
        out.append({"line_no": n, "booked_on": booked, "amount": amt, "currency": ccy,
                    "reference": util.clean(ref), "counterparty": util.clean(party)})
    if not out:
        raise Invalid("the file has no lines", field="content")
    return out


def match_line(conn, config, line, actor):
    if line["amount"] >= 0:
        return "unmatched", None
    amt, ccy = -line["amount"], line["currency"]
    ref = util.norm_ref(line["reference"])
    po = payout_store.by_reference(conn, ref) if ref else None
    if po:
        agrees = po["payout_amount"] == amt and po["target_currency"] == ccy
        if po["status"] != "sent" or not agrees:
            return "mismatch", po["id"]
        payouts.mark_paid(conn, po["id"], actor)
        batches.settle_if_done(conn, po["batch_id"], actor)
        return "matched", po["id"]
    since = util.add_days(line["booked_on"], -config.get("reconciliation.window_days"))
    found = [p for p in payout_store.sent_with_amount(conn, amt, ccy, since)
             if p["updated_at"][:10] <= line["booked_on"]]
    if len(found) == 1:
        return "suggested", found[0]["id"]
    return "unmatched", None


def _recount(conn, file_id):
    q = "SELECT COUNT(*) FROM bank_lines WHERE file_id = ? AND status = 'matched'"
    db.update(conn, "bank_files", file_id, {"matched_count": db.scalar(conn, q, (file_id,))})


def import_file(conn, config, filename, text, actor):
    lines = parse(text)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    known = db.one(conn, f"{_FILES} WHERE content_hash = ?", (digest,))
    if known:
        day, who = known["created_at"][:10], known["uploaded_by"]
        raise Conflict(f"{who} already uploaded this file on {day}", code="duplicate_file")
    fid = util.new_id("bf")
    db.insert(conn, "bank_files", {"id": fid, "filename": filename, "line_count": len(lines),
                                   "uploaded_by": actor, "created_at": util.now(),
                                   "content_hash": digest})
    todo = 0
    for ln in lines:
        status, pid = match_line(conn, config, ln, actor)
        todo += status in OPEN
        db.insert(conn, "bank_lines", {"file_id": fid, **ln, "status": status, "payout_id": pid})
    _recount(conn, fid)
    activity.record(conn, actor, "recon.imported", "bank_file", fid,
                    filename=filename, lines=len(lines), open=todo)
    if todo:
        notify.send(conn, "recon_open_lines", "clerk", filename=filename, count=todo)
    return get_file(conn, fid)


def files(conn):
    return db.many(conn, f"{_FILES} ORDER BY created_at DESC, rowid DESC")


def get_file(conn, file_id):
    bf = db.one(conn, f"{_FILES} WHERE id = ?", (file_id,))
    if bf is None:
        raise NotFound(f"no bank file {file_id}")
    bf["lines"] = db.many(conn, f"{_LINES} WHERE l.file_id = ? ORDER BY l.line_no", (file_id,))
    return bf


def _line(conn, line_id):
    ln = db.one(conn, "SELECT * FROM bank_lines WHERE id = ?", (line_id,))
    if ln is None:
        raise NotFound(f"no bank line {line_id}")
    if ln["status"] == "matched":
        raise Conflict("the line is already matched")
    return ln


def resolve(conn, line_id, reference, actor):
    ln = _line(conn, line_id)
    po = payout_store.by_reference(conn, util.norm_ref(reference))
    if po is None:
        raise Invalid(f"no payout has the reference {reference}", field="reference")
    payouts.mark_paid(conn, po["id"], actor)
    batches.settle_if_done(conn, po["batch_id"], actor)
    db.update(conn, "bank_lines", line_id, {"status": "matched", "payout_id": po["id"]})
    _recount(conn, ln["file_id"])
    activity.record(conn, actor, "recon.matched", "bank_line", str(line_id), payout_id=po["id"])
    return db.one(conn, f"{_LINES} WHERE l.id = ?", (line_id,))


def ignore(conn, line_id, actor):
    _line(conn, line_id)
    db.update(conn, "bank_lines", line_id, {"status": "ignored"})
    activity.record(conn, actor, "recon.ignored", "bank_line", str(line_id))
    return db.one(conn, f"{_LINES} WHERE l.id = ?", (line_id,))
