from larkspur import util, validate
from larkspur.errors import Conflict, Invalid
from larkspur.services import batches as batch_service
from larkspur.services import fx
from larkspur.services import payouts as payout_service
from larkspur.store import accounts as account_store
from larkspur.store import payouts as payout_store
from larkspur.web import http
from larkspur.web.http import Request, Response


def public(req: Request, payout: dict) -> dict:
    return {**payout, "overdue": payout_service.is_overdue(req.config, payout)}


def index(req: Request) -> Response:
    limit, offset = req.page()
    rows, total = payout_store.find(
        req.conn,
        status=req.query.get("status"),
        account_id=req.query.get("account_id"),
        q=validate.text(req.query, "q", required=False),
        limit=limit,
        offset=offset,
    )
    return http.listing([public(req, row) for row in rows], total, limit, offset)


def create(req: Request) -> Response:
    payout = payout_service.request(req.conn, req.config, req.json(), req.actor)
    return http.ok(public(req, payout), 201)


def quote(req: Request) -> Response:
    account = account_store.get(req.conn, validate.text(req.query, "account_id"))
    amount = validate.amount(req.query)
    target = validate.currency(req.query, "target_currency", default=account["currency"])
    return http.ok(payout_service.quote(req.conn, req.config, account, amount, target))


def show(req: Request) -> Response:
    return http.ok(public(req, payout_store.get(req.conn, req.params["id"])))


def approve(req: Request) -> Response:
    payout = payout_service.approve(req.conn, req.config, req.params["id"], req.user)
    return http.ok(public(req, payout))


def cancel(req: Request) -> Response:
    payout = payout_service.cancel(req.conn, req.params["id"], req.actor)
    return http.ok(public(req, payout))


def fail(req: Request) -> Response:
    reason = validate.text(req.json(), "reason")
    payout = payout_service.mark_failed(req.conn, req.params["id"], reason, req.actor)
    batch_service.settle_if_done(req.conn, payout["batch_id"], req.actor)
    return http.ok(public(req, payout))


def batches(req: Request) -> Response:
    limit, offset = req.page()
    rows, total = payout_store.batches(req.conn, limit, offset)
    return http.listing(rows, total, limit, offset)


def create_batch(req: Request) -> Response:
    data = req.json()
    currency = validate.currency(data)
    day = validate.day(data, "run_date", default=util.today())
    batch = batch_service.build(req.conn, currency, day, req.actor)
    if batch is None:
        raise Conflict(f"no approved payouts in {currency} are waiting")
    return http.ok(batch, 201)


def show_batch(req: Request) -> Response:
    batch = payout_store.get_batch(req.conn, req.params["id"])
    batch["payouts"] = [public(req, row) for row in payout_store.in_batch(req.conn, batch["id"])]
    return http.ok(batch)


def send_batch(req: Request) -> Response:
    return http.ok(batch_service.send(req.conn, req.params["id"], req.actor))


def export_batch(req: Request) -> Response:
    batch = payout_store.get_batch(req.conn, req.params["id"])
    text = batch_service.export_csv(req.conn, batch["id"])
    return http.csv_file(text, f"payouts-{batch['run_date']}-{batch['currency']}.csv")


def rates(req: Request) -> Response:
    return http.ok({"items": fx.latest(req.conn)})


def save_rates(req: Request) -> Response:
    data = req.json()
    day = validate.day(data, "day")
    if day is None:
        raise Invalid("day is required", field="day")
    values = data.get("rates")
    if not isinstance(values, dict):
        raise Invalid("rates must be an object of currency and rate", field="rates")
    return http.ok({"items": fx.save_rates(req.conn, day, values, req.actor)})
