from larkspur import validate
from larkspur.services import statements as statement_service
from larkspur.web import http
from larkspur.web.http import Request, Response


def index(req: Request) -> Response:
    account_id = validate.text(req.query, "account_id")
    return http.ok({"items": statement_service.closed(req.conn, account_id)})


def _statement(req: Request) -> dict:
    period = validate.period(req.params["period"])
    return statement_service.build(req.conn, req.config, req.params["account_id"], period)


def show(req: Request) -> Response:
    return http.ok(_statement(req))


def download(req: Request) -> Response:
    stmt = _statement(req)
    text = statement_service.to_csv(
        stmt,
        req.config.get("statements.csv_delimiter"),
        req.config.get("statements.csv_decimal_mark"),
    )
    return http.csv_file(text, f"statement-{stmt['account_id']}-{stmt['period']}.csv")
