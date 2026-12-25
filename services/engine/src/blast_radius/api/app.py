"""Builds the web application. Importing this module, or calling ``create_app``, starts nothing."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import TypeAdapter
from starlette.exceptions import HTTPException as StarletteHTTPException

import blast_radius
from blast_radius.a2a import a2a_routes
from blast_radius.api.demo import DemoBoard
from blast_radius.api.guard import LocalOnly
from blast_radius.api.routes import router
from blast_radius.errors import BlastError
from blast_radius.models.api import Problem
from blast_radius.models.events import RUN_EVENT
from blast_radius.paths import Paths
from blast_radius.services import Services
from blast_radius.settings import LOOPBACK, Settings

log = logging.getLogger("blast_radius.api")

OpenServices = Callable[[], AbstractAsyncContextManager[Services]]


def create_app(
    open_services: OpenServices, *, settings: Settings, paths: Paths, autopilot_token: str | None = None
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with open_services() as services:
            app.state.services = services
            waking = asyncio.create_task(_bring_up(services), name="bring-up")
            try:
                yield
            finally:
                waking.cancel()
                with suppress(asyncio.CancelledError):
                    await waking

    app = FastAPI(
        title="Blast Radius",
        version=blast_radius.__version__,
        lifespan=lifespan,
        docs_url=None,  # both pages would load their scripts from a CDN
        redoc_url=None,
        generate_unique_id_function=lambda route: route.name,
        responses={"default": {"model": Problem, "description": "What went wrong and what to do next."}},
    )
    app.state.demo = DemoBoard()
    app.state.autopilot_token = autopilot_token
    app.state.streams = 0
    app.add_middleware(LocalOnly, origins=_own_origins(settings))
    _report_errors_as_problems(app)
    app.include_router(router)
    app.router.routes += a2a_routes(lambda: app.state.services, f"http://{LOOPBACK}:{settings.api_port}")

    @app.api_route("/api/{rest:path}", methods=["GET", "POST"], include_in_schema=False)
    async def unknown_address(rest: str) -> None:
        raise HTTPException(404, f"There is nothing at /api/{rest}.")

    if (paths.web_dist / "index.html").is_file():
        app.frontend("/", directory=paths.web_dist, fallback="index.html")
    else:

        @app.get("/{rest:path}", include_in_schema=False)
        async def not_built(rest: str) -> Response:
            return PlainTextResponse("The web page has not been built yet. Run `npm run setup`.", status_code=503)

    app.openapi = lambda: _openapi(app)  # type: ignore[method-assign]
    return app


async def _bring_up(services: Services) -> None:
    try:
        await services.bring_up()
    except BlastError as error:
        log.error("%s", error.message)
    except Exception:
        # Nobody awaits this task while the server runs, so a bug in here would otherwise stay silent.
        log.exception("Could not continue the work of an earlier process")


def _own_origins(settings: Settings) -> list[str]:
    ports = [settings.api_port, *([settings.dev_port] if settings.dev else [])]
    return [f"http://{host}:{port}" for port in ports for host in ("127.0.0.1", "localhost")]


# ---------------------------------------------------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------------------------------------------------


def _problem(status: int, error: str, message: str) -> JSONResponse:
    return JSONResponse(Problem(error=error, message=message).model_dump(), status_code=status)


def _report_errors_as_problems(app: FastAPI) -> None:
    @app.exception_handler(BlastError)
    async def expected(_: Request, error: BlastError) -> Response:
        if error.status >= 500:
            log.warning("%s: %s", error.code, error.message)
        return _problem(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError) -> Response:
        return _problem(422, "invalid", _explain(error.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def http(_: Request, error: StarletteHTTPException) -> Response:
        if error.status_code in (204, 304):
            return Response(status_code=error.status_code)
        code = {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "http_error")
        return _problem(error.status_code, code, str(error.detail))

    @app.exception_handler(Exception)
    async def bug(_: Request, error: Exception) -> Response:
        # uvicorn logs the traceback. The page gets the name of the error only: messages can quote file contents.
        return _problem(500, "internal", f"Something broke inside the API ({type(error).__name__}). See .local/logs.")


def _explain(errors: Sequence[Any]) -> str:
    """``ticket: String should have at least 8 characters`` instead of pydantic's nested list."""
    parts = []
    for error in errors[:3]:
        where = ".".join(str(step) for step in error["loc"] if step not in ("body", "query", "path"))
        parts.append(f"{where}: {error['msg']}" if where else str(error["msg"]))
    return "; ".join(parts)


# ---------------------------------------------------------------------------------------------------------------------
# OpenAPI
# ---------------------------------------------------------------------------------------------------------------------


def _openapi(app: FastAPI) -> dict[str, Any]:
    """FastAPI cannot describe what an event stream carries, so the events are added here by hand."""
    if app.openapi_schema is None:
        document = get_openapi(title=app.title, version=app.version, routes=app.routes)
        events = _events_schema(RUN_EVENT)
        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        for name, schema in events.pop("$defs", {}).items():
            schemas.setdefault(name, schema)
        schemas["RunEvent"] = events
        app.openapi_schema = document
    return app.openapi_schema


def _events_schema(events: TypeAdapter[Any]) -> dict[str, Any]:
    return events.json_schema(ref_template="#/components/schemas/{model}", mode="serialization")
