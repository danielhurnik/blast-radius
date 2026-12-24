from larkspur import validate
from larkspur.services import holds as hold_service
from larkspur.services import transfers as transfer_service
from larkspur.store import transfers as transfer_store
from larkspur.web import http


def index(req: http.Request) -> http.Response:
    limit, offset = req.page()
    rows, total = transfer_store.find(req.conn, req.query.get("account_id"), limit, offset)
    return http.listing(rows, total, limit, offset)


def create(req: http.Request) -> http.Response:
    transfer = transfer_service.create(req.conn, req.config, req.json(), req.actor)
    return http.ok(transfer, status=201)


def reverse(req: http.Request) -> http.Response:
    return http.ok(transfer_service.reverse(req.conn, req.params["id"], req.actor))


def holds(req: http.Request) -> http.Response:
    limit, offset = req.page()
    rows, total = transfer_store.find_holds(
        req.conn,
        account_id=req.query.get("account_id"),
        status=req.query.get("status"),
        limit=limit,
        offset=offset,
    )
    return http.listing(rows, total, limit, offset)


def place_hold(req: http.Request) -> http.Response:
    hold = hold_service.place(req.conn, req.config, req.json(), req.actor)
    return http.ok(hold, status=201)


def extend_hold(req: http.Request) -> http.Response:
    hold = hold_service.extend(req.conn, req.config, req.params["id"], req.json(), req.actor)
    return http.ok(hold)


def release_hold(req: http.Request) -> http.Response:
    return http.ok(hold_service.release(req.conn, req.params["id"], req.actor))


def capture_hold(req: http.Request) -> http.Response:
    to_account = validate.text(req.json(), "to_account")
    return http.ok(hold_service.capture(req.conn, req.params["id"], to_account, req.actor))
