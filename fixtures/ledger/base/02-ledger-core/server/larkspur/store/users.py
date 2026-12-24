import hashlib
import secrets

from larkspur import db, util
from larkspur.errors import NotFound

# Weakest first. Position decides who may do what.
ROLES = ("viewer", "clerk", "approver", "admin")


def get(conn, user_id: str) -> dict:
    user = db.one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
    if user is None:
        raise NotFound(f"no user {user_id}")
    return user


def by_email(conn, email: str) -> dict | None:
    return db.one(conn, "SELECT * FROM users WHERE email = ?", (email,))


def everyone(conn) -> list[dict]:
    return db.many(conn, "SELECT * FROM users ORDER BY name, email")


def add(conn, user: dict) -> None:
    db.insert(conn, "users", user)


def patch(conn, user_id: str, **values) -> dict:
    get(conn, user_id)
    if values:
        db.update(conn, "users", user_id, values)
    return get(conn, user_id)


def with_role(conn, role: str) -> list[dict]:
    roles = ROLES[ROLES.index(role):]
    marks = ", ".join("?" for _ in roles)
    return db.many(
        conn,
        f"SELECT * FROM users WHERE active = 1 AND role IN ({marks}) ORDER BY name, email",
        roles,
    )


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def open_session(conn, user_id: str, hours: int) -> str:
    token = secrets.token_urlsafe(32)
    created = util.now()
    db.insert(conn, "sessions", {
        "token_hash": _digest(token),
        "user_id": user_id,
        "expires_at": util.shift(created, hours * 3600),
        "created_at": created,
    })
    return token


def session_user(conn, token: str) -> dict | None:
    return db.one(
        conn,
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id"
        " WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
        (_digest(token), util.now()),
    )


def close_session(conn, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(token),))


def prune_sessions(conn) -> int:
    return conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (util.now(),)).rowcount
