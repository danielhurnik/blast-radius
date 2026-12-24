from larkspur import util, validate
from larkspur.services import accounts as account_service
from larkspur.store import accounts as account_store
from larkspur.store import journal as journal_store
from larkspur.web import http

STATUSES = ("open", "frozen", "closed")


def index(req: http.Request) -> http.Response:
    limit, offset = req.page()
    rows, total = account_store.find(
        req.conn,
        kind=req.query.get("kind"),
        status=req.query.get("status"),
        q=validate.text(req.query, "q", required=False),
        limit=limit,
        offset=offset,
    )
    items = [account_service.with_balances(req.conn, row) for row in rows]
    return http.listing(items, total, limit, offset)


def create(req: http.Request) -> http.Response:
    account = account_service.open_account(req.conn, req.json(), req.actor)
    return http.ok(account, status=201)


def show(req: http.Request) -> http.Response:
    return http.ok(account_service.describe(req.conn, req.params["id"]))


def set_status(req: http.Request) -> http.Response:
    status = validate.choice(req.json(), "status", STATUSES)
    account = account_service.change_status(req.conn, req.params["id"], status, req.actor)
    return http.ok(account)


def lines(req: http.Request) -> http.Response:
    account = account_store.get(req.conn, req.params["id"])
    start = validate.day(req.query, "from")
    end = validate.day(req.query, "to")
    if end is not None:
        end = util.add_days(end, 1)
    return http.ok({"items": journal_store.lines(req.conn, account["id"], start, end)})
