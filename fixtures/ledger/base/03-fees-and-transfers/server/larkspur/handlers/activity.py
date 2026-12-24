from larkspur.services import activity as activity_service
from larkspur.web import http


def index(req: http.Request) -> http.Response:
    limit, offset = req.page()
    rows, total = activity_service.recent(
        req.conn,
        subject_type=req.query.get("subject_type"),
        subject_id=req.query.get("subject_id"),
        actor=req.query.get("actor"),
        limit=limit,
        offset=offset,
    )
    return http.listing(rows, total, limit, offset)
