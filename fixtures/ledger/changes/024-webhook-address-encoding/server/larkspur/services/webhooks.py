"""Webhooks: who is told about what, and how the message gets there.

`emit` only queues. The push-webhooks job calls `deliver` for everything that is due.
"""

import hashlib
import hmac
import http.client
import json
import secrets
import string
import urllib.error
import urllib.request
from collections.abc import Callable
from urllib.parse import quote, urlsplit, urlunsplit

from larkspur import util, validate
from larkspur.errors import Invalid
from larkspur.services import activity
from larkspur.store import accounts as account_store
from larkspur.store import webhooks as webhook_store


def _transfer_data(transfer: dict) -> dict:
    data = {"account_id": transfer["to_account"], "transfer_id": transfer["id"]}
    return data | {key: transfer[key] for key in ("amount", "fee", "currency", "memo")}


def _payout_data(payout: dict) -> dict:
    fields = "reference status amount fee currency payout_amount target_currency".split()
    data = {"account_id": payout["account_id"], "payout_id": payout["id"]}
    return data | {key: payout[key] for key in fields}


def _failed_payout_data(payout: dict) -> dict:
    return {**_payout_data(payout), "reason": payout["failure_reason"]}


def _statement_data(statement: dict) -> dict:
    return {key: statement[key] for key in ("account_id", "period", "currency", "closing")}


EVENTS: dict[str, Callable[[dict], dict]] = {
    "transfer.created": _transfer_data,
    "transfer.reversed": _transfer_data,
    "payout.approved": _payout_data,
    "payout.sent": _payout_data,
    "payout.paid": _payout_data,
    "payout.failed": _failed_payout_data,
    "payout.cancelled": _payout_data,
    "statement.ready": _statement_data,
}


def validate_subscription(url: str, events: list[str]) -> None:
    try:
        parts = urlsplit(url)
    except ValueError:
        raise Invalid("url is not a valid address", field="url") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Invalid("url must start with http:// or https://", field="url")
    if not isinstance(events, list) or not events:
        raise Invalid("choose at least one event", field="events")
    for event in events:
        if not isinstance(event, str) or event not in EVENTS:
            raise Invalid(f"unknown event {event}", field="events")


def subscribe(conn, data: dict, actor: str) -> dict:
    url = validate.text(data, "url", max_len=500)
    events = data.get("events")
    validate_subscription(url, events)
    account_id = validate.text(data, "account_id", required=False)
    if account_id:
        account_store.get(conn, account_id)
    endpoint = {
        "id": util.new_id("wh"),
        "account_id": account_id or None,
        "url": url,
        "secret": secrets.token_hex(32),
        "events": ",".join(dict.fromkeys(events)),
        "active": 1,
        "created_at": util.now(),
    }
    webhook_store.add(conn, endpoint)
    activity.record(conn, actor, "webhook.added", "webhook", endpoint["id"], url=url)
    return {**describe(endpoint), "secret": endpoint["secret"]}


def unsubscribe(conn, endpoint_id: str, actor: str) -> None:
    endpoint = webhook_store.get(conn, endpoint_id)
    webhook_store.deactivate(conn, endpoint_id)
    activity.record(conn, actor, "webhook.removed", "webhook", endpoint_id, url=endpoint["url"])


def describe(endpoint: dict) -> dict:
    """The endpoint as the API shows it. The secret is shown once, by `subscribe`."""
    shown = {key: endpoint[key] for key in ("id", "account_id", "url", "events", "active")}
    shown["events"] = endpoint["events"].split(",")
    shown["active"] = bool(endpoint["active"])
    return {**shown, "created_at": endpoint["created_at"]}


def emit(conn, event: str, subject: dict) -> int:
    """Queue the event for every endpoint that wants it and return how many there were."""
    data = EVENTS[event](subject)
    queued = 0
    for endpoint in webhook_store.active(conn):
        concerned = endpoint["account_id"] in (None, data["account_id"])
        if not concerned or event not in endpoint["events"].split(","):
            continue
        delivery_id, created = util.new_id("whd"), util.now()
        message = {"id": delivery_id, "event": event, "created_at": created, "data": data}
        webhook_store.queue(conn, {
            "id": delivery_id,
            "endpoint_id": endpoint["id"],
            "event": event,
            "payload": json.dumps(message, ensure_ascii=False),
            "next_attempt_at": created,
            "created_at": created,
        })
        queued += 1
    return queued


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def backoff(attempts: int, base: int) -> int:
    """Seconds to wait after the given number of failed attempts."""
    return base * 2 ** (attempts - 1)


def _ascii_url(url: str) -> str:
    """The address as HTTP needs it: IDNA for the host, percent escapes for the rest.

    What is escaped already stays as it is.
    """
    parts = urlsplit(url)
    host, colon, port = parts.netloc.partition(":")
    netloc = host.encode("idna").decode("ascii") + colon + port
    return quote(urlunsplit(parts._replace(netloc=netloc)), safe=string.punctuation)


def post_json(url: str, body: bytes, headers: dict, timeout: int) -> int:
    """Send the body and return the HTTP status, 0 when nobody answered.

    An address that nothing can be sent to counts as no answer: it must not stop the others.
    """
    try:
        request = urllib.request.Request(_ascii_url(url), data=body, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except (OSError, ValueError, http.client.HTTPException):
        return 0


def deliver(conn, config, delivery: dict, post=post_json) -> bool:
    """Try one delivery and store the outcome."""
    endpoint = webhook_store.get(conn, delivery["endpoint_id"])
    if not endpoint["active"]:
        webhook_store.mark(conn, delivery["id"], status="failed", next_attempt_at=None)
        return False
    body = delivery["payload"].encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Larkspur-Event": delivery["event"],
        "X-Larkspur-Signature": sign(endpoint["secret"], body),
    }
    code = post(endpoint["url"], body, headers, config.get("webhooks.timeout_seconds"))
    attempts = delivery["attempts"] + 1
    outcome = {"attempts": attempts, "response_code": code or None, "next_attempt_at": None}
    delivered = 200 <= code < 300
    if delivered:
        outcome["status"] = "delivered"
    elif attempts >= config.get("webhooks.max_attempts"):
        outcome["status"] = "failed"
    else:
        wait = backoff(attempts, config.get("webhooks.retry_base_seconds"))
        outcome["next_attempt_at"] = util.shift(util.now(), wait)
    webhook_store.mark(conn, delivery["id"], **outcome)
    return delivered


def requeue(conn, delivery_id: str) -> dict:
    webhook_store.get_delivery(conn, delivery_id)
    return webhook_store.mark(
        conn, delivery_id, status="pending", attempts=0, next_attempt_at=util.now()
    )
