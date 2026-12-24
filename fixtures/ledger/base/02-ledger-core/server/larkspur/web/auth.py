import hashlib
import hmac
import secrets

from larkspur.errors import Forbidden, Unauthorized
from larkspur.store import users as user_store

ROUNDS = 60_000
MIN_PASSWORD = 10


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), ROUNDS)
    return f"{salt}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, _, digest = stored.partition("$")
    if not salt or not digest:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def bearer(headers: dict[str, str]) -> str | None:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def authenticate(conn, headers: dict[str, str]) -> dict | None:
    token = bearer(headers)
    if token is None:
        return None
    return user_store.session_user(conn, token)


def has_role(user: dict, role: str) -> bool:
    return user_store.ROLES.index(user["role"]) >= user_store.ROLES.index(role)


def require(user: dict | None, role: str) -> None:
    if user is None:
        raise Unauthorized("sign in first")
    if not has_role(user, role):
        raise Forbidden(f"this needs the role {role}")
