import logging
import sqlite3
from http import HTTPStatus
from wsgiref.simple_server import make_server

from larkspur import db
from larkspur.config import Config
from larkspur.errors import LedgerError
from larkspur.handlers import (
    accounts,
    activity,
    fees,
    journal,
    payouts,
    recon,
    statements,
    transfers,
    users,
    webhooks,
)
from larkspur.web import auth, http
from larkspur.web.router import Router

log = logging.getLogger("larkspur")


def build_router() -> Router:
    router = Router()
    add = router.add

    add("POST", "/api/session", users.sign_in, role=None)
    add("DELETE", "/api/session", users.sign_out)
    add("GET", "/api/me", users.me)
    add("PATCH", "/api/me", users.update_me)
    add("GET", "/api/notifications", users.notifications)
    add("POST", "/api/notifications/{id}/read", users.read_notification)
    add("GET", "/api/users", users.index, role="admin")
    add("POST", "/api/users", users.create, role="admin")
    add("PATCH", "/api/users/{id}", users.update, role="admin")

    add("GET", "/api/accounts", accounts.index)
    add("POST", "/api/accounts", accounts.create, role="clerk")
    add("GET", "/api/accounts/{id}", accounts.show)
    add("POST", "/api/accounts/{id}/status", accounts.set_status, role="approver")
    add("GET", "/api/accounts/{id}/lines", accounts.lines)

    add("GET", "/api/journal", journal.index)
    add("POST", "/api/journal", journal.create, role="approver")
    add("GET", "/api/journal/{id}", journal.show)
    add("POST", "/api/journal/{id}/reverse", journal.reverse, role="approver")

    add("GET", "/api/transfers", transfers.index)
    add("POST", "/api/transfers", transfers.create, role="clerk")
    add("POST", "/api/transfers/{id}/reverse", transfers.reverse, role="approver")
    add("GET", "/api/holds", transfers.holds)
    add("POST", "/api/holds", transfers.place_hold, role="clerk")
    add("POST", "/api/holds/{id}/extend", transfers.extend_hold, role="clerk")
    add("POST", "/api/holds/{id}/release", transfers.release_hold, role="clerk")
    add("POST", "/api/holds/{id}/capture", transfers.capture_hold, role="approver")

    add("GET", "/api/fees", fees.index)
    add("GET", "/api/fees/{code}/quote", fees.quote)
    add("PUT", "/api/fees/{code}", fees.save, role="admin")
    add("GET", "/api/activity", activity.index, role="approver")

    add("GET", "/api/rates", payouts.rates)
    add("POST", "/api/rates", payouts.save_rates, role="approver")
    add("GET", "/api/payouts", payouts.index)
    add("POST", "/api/payouts", payouts.create, role="clerk")
    add("GET", "/api/payouts/quote", payouts.quote)
    add("GET", "/api/payouts/{id}", payouts.show)
    add("POST", "/api/payouts/{id}/approve", payouts.approve, role="approver")
    add("POST", "/api/payouts/{id}/cancel", payouts.cancel, role="approver")
    add("POST", "/api/payouts/{id}/fail", payouts.fail, role="approver")
    add("GET", "/api/payout-batches", payouts.batches)
    add("POST", "/api/payout-batches", payouts.create_batch, role="approver")
    add("GET", "/api/payout-batches/{id}", payouts.show_batch)
    add("POST", "/api/payout-batches/{id}/send", payouts.send_batch, role="approver")
    add("GET", "/api/payout-batches/{id}/export", payouts.export_batch, role="approver")

    add("GET", "/api/statements", statements.index)
    add("GET", "/api/statements/{account_id}/{period}", statements.show)
    add("GET", "/api/statements/{account_id}/{period}/csv", statements.download)

    add("GET", "/api/recon/files", recon.index)
    add("POST", "/api/recon/files", recon.upload, role="clerk")
    add("GET", "/api/recon/files/{id}", recon.show)
    add("POST", "/api/recon/lines/{id}/match", recon.match, role="approver")
    add("POST", "/api/recon/lines/{id}/ignore", recon.ignore, role="clerk")

    add("GET", "/api/webhooks", webhooks.index, role="admin")
    add("POST", "/api/webhooks", webhooks.create, role="admin")
    add("DELETE", "/api/webhooks/{id}", webhooks.remove, role="admin")
    add("GET", "/api/webhooks/{id}/deliveries", webhooks.deliveries, role="admin")
    add("POST", "/api/webhooks/deliveries/{id}/retry", webhooks.retry, role="admin")
    return router


class App:
    def __init__(self, config: Config, conn: sqlite3.Connection):
        self.config = config
        self.conn = conn
        self.router = build_router()

    def handle(self, req: http.Request) -> http.Response:
        try:
            route, params = self.router.match(req.method, req.path)
            req.user = auth.authenticate(self.conn, req.headers)
            if route.role is not None:
                auth.require(req.user, route.role)
            req.params = params
            req.conn = self.conn
            req.config = self.config
            response = route.handler(req)
            self.conn.commit()
            return response
        except LedgerError as exc:
            self.conn.rollback()
            return http.error(exc)
        except Exception:
            self.conn.rollback()
            log.exception("%s %s failed", req.method, req.path)
            body = {"code": "internal", "message": "Something went wrong", "field": None}
            return http.ok({"error": body}, status=500)

    def __call__(self, environ, start_response):
        response = self.handle(http.Request.from_environ(environ))
        headers = [*response.headers.items(), ("Content-Length", str(len(response.body)))]
        if response.body:
            headers.append(("Content-Type", response.content_type))
        status = HTTPStatus(response.status)
        start_response(f"{status.value} {status.phrase}", headers)
        return [response.body]


def create_app(config: Config) -> App:
    conn = db.connect(config.get("database.path"))
    db.migrate(conn)
    return App(config, conn)


def serve(app: App) -> None:
    logging.basicConfig(
        level=app.config.get("logging.level").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    host, port = app.config.get("server.host"), app.config.get("server.port")
    with make_server(host, port, app) as server:
        log.info("listening on http://%s:%s (%s)", host, port, app.config.env)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            log.info("stopped")
