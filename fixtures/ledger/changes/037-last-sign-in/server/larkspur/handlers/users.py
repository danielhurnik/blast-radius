from larkspur import util, validate
from larkspur.errors import Conflict, Invalid, Unauthorized
from larkspur.services import activity, notify
from larkspur.store import users as user_store
from larkspur.web import auth, http
from larkspur.web.http import Request, Response

LOCALES = ("en", "cs")


def public(user: dict) -> dict:
    fields = ("id", "email", "name", "role", "locale", "active", "created_at", "last_sign_in_at")
    return {**{key: user[key] for key in fields}, "active": bool(user["active"])}


def sign_in(req: Request) -> Response:
    data = req.json()
    email = validate.email(data)
    password = data.get("password")
    user = user_store.by_email(req.conn, email)
    if (
        user is None
        or not user["active"]
        or not isinstance(password, str)
        or not auth.check_password(password, user["password_hash"])
    ):
        raise Unauthorized("wrong e-mail or password", code="bad_credentials")
    token = user_store.open_session(req.conn, user["id"], req.config.get("server.session_hours"))
    user = user_store.patch(req.conn, user["id"], last_sign_in_at=util.now())
    activity.record(req.conn, email, "user.signed_in", "user", user["id"])
    return http.ok({"token": token, "user": public(user)}, 201)


def sign_out(req: Request) -> Response:
    user_store.close_session(req.conn, auth.bearer(req.headers))
    return http.no_content()


def me(req: Request) -> Response:
    return http.ok(public(req.user))


def update_me(req: Request) -> Response:
    data, values = req.json(), {}
    if "name" in data:
        values["name"] = validate.text(data, "name", max_len=100)
    if "locale" in data:
        values["locale"] = validate.choice(data, "locale", LOCALES)
    return http.ok(public(user_store.patch(req.conn, req.user["id"], **values)))


def notifications(req: Request) -> Response:
    return http.ok({"items": notify.unread(req.conn, req.user["id"])})


def read_notification(req: Request) -> Response:
    notify.mark_read(req.conn, req.user["id"], req.params["id"])
    return http.no_content()


def index(req: Request) -> Response:
    return http.ok({"items": [public(user) for user in user_store.everyone(req.conn)]})


def create(req: Request) -> Response:
    data = req.json()
    email = validate.email(data)
    password = data.get("password")
    if not isinstance(password, str) or len(password) < auth.MIN_PASSWORD:
        raise Invalid(
            f"password needs at least {auth.MIN_PASSWORD} characters", field="password"
        )
    user = {
        "id": util.new_id("usr"),
        "email": email,
        "name": validate.text(data, "name", max_len=100),
        "role": validate.choice(data, "role", user_store.ROLES),
        "locale": validate.choice(data, "locale", LOCALES, default="en"),
        "password_hash": auth.hash_password(password),
        "active": 1,
        "created_at": util.now(),
        "last_sign_in_at": None,
    }
    if user_store.by_email(req.conn, email):
        raise Conflict(f"{email} already has an account", field="email")
    user_store.add(req.conn, user)
    activity.record(req.conn, req.actor, "user.created", "user", user["id"], role=user["role"])
    return http.ok(public(user), 201)


def update(req: Request) -> Response:
    data, values = req.json(), {}
    user = user_store.get(req.conn, req.params["id"])
    if "name" in data:
        values["name"] = validate.text(data, "name", max_len=100)
    if "role" in data:
        values["role"] = validate.choice(data, "role", user_store.ROLES)
    if "active" in data:
        if not isinstance(data["active"], bool):
            raise Invalid("active must be true or false", field="active")
        values["active"] = int(data["active"])
    if user["id"] == req.user["id"]:
        if values.get("role", user["role"]) != user["role"] or values.get("active") == 0:
            raise Conflict("you cannot demote or deactivate yourself")
    if values:
        user = user_store.patch(req.conn, user["id"], **values)
        activity.record(req.conn, req.actor, "user.updated", "user", user["id"], **values)
    return http.ok(public(user))
