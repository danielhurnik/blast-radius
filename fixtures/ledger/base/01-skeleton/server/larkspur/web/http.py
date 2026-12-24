from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl

from larkspur.errors import Invalid, LedgerError

if TYPE_CHECKING:
    from larkspur.config import Config


@dataclass
class Request:
    method: str
    path: str
    query: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    params: dict[str, str] = field(default_factory=dict)
    conn: sqlite3.Connection | None = None
    config: Config | None = None
    user: dict | None = None

    @classmethod
    def from_environ(cls, environ: dict) -> Request:
        headers = {
            name[5:].replace("_", "-").lower(): value
            for name, value in environ.items()
            if name.startswith("HTTP_")
        }
        if environ.get("CONTENT_TYPE"):
            headers["content-type"] = environ["CONTENT_TYPE"]
        length = int(environ.get("CONTENT_LENGTH") or 0)
        # WSGI hands over the path as latin-1 whatever the client sent
        path = environ.get("PATH_INFO", "/").encode("latin-1").decode("utf-8", "replace")
        return cls(
            method=environ["REQUEST_METHOD"].upper(),
            path=path,
            query=dict(parse_qsl(environ.get("QUERY_STRING", ""))),
            headers=headers,
            body=environ["wsgi.input"].read(length) if length else b"",
        )

    def json(self) -> dict:
        if not self.body:
            return {}
        try:
            data = json.loads(self.body)
        except ValueError:
            raise Invalid("the request body is not valid JSON") from None
        if not isinstance(data, dict):
            raise Invalid("the request body must be a JSON object")
        return data

    def page(self) -> tuple[int, int]:
        limit = self._number("limit", self.config.get("server.page_size"))
        offset = self._number("offset", 0)
        return max(1, min(limit, self.config.get("server.max_page_size"))), offset

    def _number(self, name: str, default: int) -> int:
        raw = self.query.get(name)
        if not raw:
            return default
        if not (raw.isascii() and raw.isdigit()):
            raise Invalid(f"{name} must be a whole number", field=name)
        return int(raw)

    @property
    def actor(self) -> str:
        return self.user["email"]


@dataclass
class Response:
    status: int
    body: bytes = b""
    content_type: str = "application/json; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)


def ok(data, status: int = 200) -> Response:
    return Response(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))


def no_content() -> Response:
    return Response(204)


def listing(items: list, total: int, limit: int, offset: int) -> Response:
    return ok({"items": items, "total": total, "limit": limit, "offset": offset})


def csv_file(text: str, filename: str) -> Response:
    return Response(
        200,
        text.encode("utf-8"),
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def error(exc: LedgerError) -> Response:
    body = {"code": exc.code, "message": exc.message, "field": exc.field}
    return ok({"error": body}, status=exc.status)
