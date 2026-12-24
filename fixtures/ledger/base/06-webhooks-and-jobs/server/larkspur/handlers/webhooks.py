from larkspur.services import webhooks as webhook_service
from larkspur.store import webhooks as webhook_store
from larkspur.web import http
from larkspur.web.http import Request, Response


def _delivery(row: dict) -> dict:
    return {key: value for key, value in row.items() if key != "payload"}


def index(req: Request) -> Response:
    endpoints = webhook_store.active(req.conn)
    return http.ok({"items": [webhook_service.describe(endpoint) for endpoint in endpoints]})


def create(req: Request) -> Response:
    return http.ok(webhook_service.subscribe(req.conn, req.json(), req.actor), 201)


def remove(req: Request) -> Response:
    webhook_service.unsubscribe(req.conn, req.params["id"], req.actor)
    return http.no_content()


def deliveries(req: Request) -> Response:
    endpoint = webhook_store.get(req.conn, req.params["id"])
    limit, offset = req.page()
    rows, total = webhook_store.deliveries(req.conn, endpoint["id"], limit, offset)
    return http.listing([_delivery(row) for row in rows], total, limit, offset)


def retry(req: Request) -> Response:
    return http.ok(_delivery(webhook_service.requeue(req.conn, req.params["id"])))
