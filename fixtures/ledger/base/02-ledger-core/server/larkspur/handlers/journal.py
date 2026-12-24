from larkspur import validate
from larkspur.errors import Invalid
from larkspur.services import activity
from larkspur.services import journal as journal_service
from larkspur.store import journal as journal_store
from larkspur.web import http


def index(req: http.Request) -> http.Response:
    limit, offset = req.page()
    rows, total = journal_store.entries(
        req.conn,
        start=validate.day(req.query, "from"),
        end=validate.day(req.query, "to"),
        account_id=req.query.get("account_id"),
        kind=req.query.get("kind"),
        limit=limit,
        offset=offset,
    )
    return http.listing(rows, total, limit, offset)


def _pairs(data: dict) -> list[tuple[str, int]]:
    postings = data.get("postings")
    if not isinstance(postings, list) or not all(isinstance(line, dict) for line in postings):
        raise Invalid("postings must be a list of account_id and amount", field="postings")
    return [
        (validate.text(line, "account_id"), validate.integer(line, "amount")) for line in postings
    ]


def create(req: http.Request) -> http.Response:
    data = req.json()
    entry = journal_service.post(
        req.conn,
        "manual",
        _pairs(data),
        validate.text(data, "memo"),
        req.actor,
        day=validate.day(data, "entry_date"),
    )
    activity.record(req.conn, req.actor, "journal.posted", "entry", entry["id"], memo=entry["memo"])
    return http.ok(entry, status=201)


def show(req: http.Request) -> http.Response:
    return http.ok(journal_store.get_entry(req.conn, req.params["id"]))


def reverse(req: http.Request) -> http.Response:
    entry_id = req.params["id"]
    memo = validate.text(req.json(), "memo", required=False)
    entry = journal_service.reverse(req.conn, entry_id, req.actor, memo)
    activity.record(
        req.conn, req.actor, "journal.reversed", "entry", entry_id, reversal=entry["id"]
    )
    return http.ok(entry, status=201)
