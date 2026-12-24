from larkspur import validate
from larkspur.services import fees as fee_service
from larkspur.web import http


def index(req: http.Request) -> http.Response:
    return http.ok({"items": fee_service.list_plans(req.conn)})


def quote(req: http.Request) -> http.Response:
    amount = validate.amount(req.query)
    return http.ok(fee_service.quote(req.conn, req.params["code"], amount))


def save(req: http.Request) -> http.Response:
    plan = fee_service.save_plan(req.conn, req.params["code"], req.json(), req.actor)
    return http.ok(plan)
