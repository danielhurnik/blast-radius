import copy
import json
import sqlite3

from larkspur import db, util
from larkspur.app import App
from larkspur.config import Config, load_config
from larkspur.services import journal
from larkspur.store import accounts as account_store
from larkspur.store import users as user_store
from larkspur.web.http import Request, Response


def make_conn() -> sqlite3.Connection:
    conn = db.connect(":memory:")
    db.migrate(conn)
    return conn


def make_config(**overrides) -> Config:
    config = load_config("development", environ={})
    config.set("database.path", ":memory:")
    for name, value in overrides.items():
        config.set(name.replace("__", "."), value)
    return config


def make_user(conn, role: str = "admin", email: str | None = None, locale: str = "en") -> dict:
    email = email or f"{role}@example.com"
    user = user_store.by_email(conn, email)
    if user is not None:
        return user
    user_id = util.new_id("usr")
    user_store.add(
        conn,
        {
            "id": user_id,
            "email": email,
            "name": email.split("@")[0].title(),
            "role": role,
            "locale": locale,
            "password_hash": "x",
            "active": 1,
            "created_at": util.now(),
        },
    )
    return user_store.get(conn, user_id)


def make_account(
    conn, kind: str = "seller", currency: str = "EUR", name: str = "Kiln & Thistle"
) -> dict:
    account_id = util.new_id("acc")
    account_store.add(
        conn,
        {
            "id": account_id,
            "name": name,
            "kind": kind,
            "currency": currency,
            "created_at": util.now(),
        },
    )
    return account_store.get(conn, account_id)


def fund(conn, account_id: str, amount: int) -> None:
    currency = account_store.get(conn, account_id)["currency"]
    cash = account_store.system(conn, "cash", currency)
    journal.post(conn, "manual", [(cash["id"], -amount), (account_id, amount)], "Deposit", "cli")


def set_rates(conn, day: str = "2025-01-02", **rates: str) -> None:
    for quote, rate in rates.items():
        db.insert(conn, "fx_rates", {"day": day, "quote": quote, "rate": rate})


class Client:
    def __init__(self, role: str = "admin", config: Config | None = None):
        self.config = config or make_config()
        self.conn = make_conn()
        self.app = App(self.config, self.conn)
        self._sign_in(role)

    def _sign_in(self, role: str) -> None:
        self.user = make_user(self.conn, role)
        hours = self.config.get("server.session_hours")
        self.token = user_store.open_session(self.conn, self.user["id"], hours)

    def as_role(self, role: str) -> "Client":
        other = copy.copy(self)
        other._sign_in(role)
        return other

    def raw(
        self, method: str, path: str, query: dict | None = None, body: bytes = b""
    ) -> Response:
        # a refused request rolls back, which must not take the fixtures with it
        self.conn.commit()
        headers = {"authorization": f"Bearer {self.token}"} if self.token else {}
        query = {name: str(value) for name, value in (query or {}).items()}
        return self.app.handle(Request(method, path, query=query, headers=headers, body=body))

    def _call(self, method, path, query=None, body=None) -> tuple[int, dict]:
        data = b"" if body is None else json.dumps(body).encode("utf-8")
        response = self.raw(method, path, query, data)
        return response.status, json.loads(response.body) if response.body else {}

    def get(self, path: str, **query) -> tuple[int, dict]:
        return self._call("GET", path, query=query)

    def post(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        return self._call("POST", path, body=body)

    def put(self, path: str, body: dict) -> tuple[int, dict]:
        return self._call("PUT", path, body=body)

    def patch(self, path: str, body: dict) -> tuple[int, dict]:
        return self._call("PATCH", path, body=body)

    def delete(self, path: str) -> tuple[int, dict]:
        return self._call("DELETE", path)
