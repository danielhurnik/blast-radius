"""Keeps other web pages out.

Listening on 127.0.0.1 stops other machines, not the browser on this one: any page that is open in it can send requests
to local ports, and through DNS rebinding it could even read the answers. There is no login to stop it, so every
request has to come from our own page or from a program that is not a browser.

- The Host header must name this machine. That ends DNS rebinding, where the page's own domain points here.
- Requests to the API that a browser marks as coming from another site, or whose Origin is not ours, are refused.
- Requests that change something need a JSON body. A web form cannot send one without asking first (CORS preflight),
  and this server never says yes to that question.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from blast_radius.runtime.egress import is_loopback

MAX_BODY = 256_000
_READING = {"GET", "HEAD"}
_API = ("/api/", "/a2a/", "/.well-known/")

_HEADERS = {
    # The page may only load and call what this server sends. That also makes the browser enforce "no CDN, no tracking".
    "content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
}


class LocalOnly:
    """ASGI middleware. ``origins`` are the addresses our own page is served from."""

    def __init__(self, app: ASGIApp, *, origins: Iterable[str]) -> None:
        self._app = app
        self._origins = frozenset(origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if scope["type"] != "http":  # there are no web sockets here
            await send({"type": "websocket.close", "code": 1008})
            return
        refusal = self._problem(scope)
        if refusal is not None:
            await _refuse(send, *refusal)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _HEADERS.items():
                    headers[name] = value
                if scope["path"].startswith(_API) and "cache-control" not in headers:
                    headers["cache-control"] = "no-store"
            await send(message)

        await self._app(scope, receive, with_headers)

    def _problem(self, scope: Scope) -> tuple[int, str, str] | None:
        headers = Headers(scope=scope)
        if not _names_this_machine(headers.get("host", "")):
            return 400, "foreign_host", "This server only answers to 127.0.0.1 and localhost."
        reading = scope["method"] in _READING
        if reading and not scope["path"].startswith(_API):
            return None  # the page itself: following a link to it from somewhere else is fine
        origin = headers.get("origin")
        if origin is not None and origin not in self._origins:
            return 403, "foreign_origin", "Requests from other web pages are refused."
        site = headers.get("sec-fetch-site", "same-origin")
        if site != "same-origin" and not (reading and site == "none"):
            return 403, "foreign_origin", "Requests from other web pages are refused."
        if reading:
            return None
        if headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            return 415, "json_only", "Send a JSON body with `Content-Type: application/json`."
        length = headers.get("content-length", "")
        if not length.isdecimal():
            return 411, "length_required", "Send a Content-Length header."
        if int(length) > MAX_BODY:
            return 413, "too_large", f"The request is larger than {MAX_BODY // 1000} kB."
        return None


def _names_this_machine(host: str) -> bool:
    try:
        name = urlsplit(f"//{host}").hostname
    except ValueError:  # an opening bracket without the closing one
        return False
    return name is not None and is_loopback(name)


async def _refuse(send: Send, status: int, error: str, message: str) -> None:
    body = json.dumps({"error": error, "message": message}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    headers += [(name.encode(), value.encode()) for name, value in _HEADERS.items()]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
