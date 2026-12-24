from larkspur import validate
from larkspur.errors import Invalid, NotFound
from larkspur.services import recon as recon_service
from larkspur.web import http
from larkspur.web.http import Request, Response


def index(req: Request) -> Response:
    return http.ok({"items": recon_service.files(req.conn)})


def upload(req: Request) -> Response:
    data = req.json()
    filename = validate.text(data, "filename")
    content = data.get("content")
    if not isinstance(content, str) or not content.strip():
        raise Invalid("the file is empty", field="content")
    bank_file = recon_service.import_file(req.conn, req.config, filename, content, req.actor)
    return http.ok(bank_file, 201)


def show(req: Request) -> Response:
    return http.ok(recon_service.get_file(req.conn, req.params["id"]))


def _line_id(req: Request) -> int:
    try:
        return int(req.params["id"])
    except ValueError:
        raise NotFound(f"no bank line {req.params['id']}") from None


def match(req: Request) -> Response:
    payout_id = validate.text(req.json(), "payout_id")
    return http.ok(recon_service.resolve(req.conn, _line_id(req), payout_id, req.actor))


def ignore(req: Request) -> Response:
    return http.ok(recon_service.ignore(req.conn, _line_id(req), req.actor))
