from larkspur import db
from larkspur.errors import NotFound


def add(conn, endpoint: dict) -> None:
    db.insert(conn, "webhook_endpoints", endpoint)


def get(conn, endpoint_id: str) -> dict:
    row = db.one(conn, "SELECT * FROM webhook_endpoints WHERE id = ?", (endpoint_id,))
    if row is None:
        raise NotFound(f"no webhook endpoint {endpoint_id}")
    return row


def active(conn) -> list[dict]:
    return db.many(
        conn,
        "SELECT * FROM webhook_endpoints WHERE active = 1 ORDER BY created_at DESC, rowid DESC",
    )


def deactivate(conn, endpoint_id: str) -> None:
    db.update(conn, "webhook_endpoints", endpoint_id, {"active": 0})


def queue(conn, delivery: dict) -> None:
    db.insert(conn, "webhook_deliveries", delivery)


def get_delivery(conn, delivery_id: str) -> dict:
    row = db.one(conn, "SELECT * FROM webhook_deliveries WHERE id = ?", (delivery_id,))
    if row is None:
        raise NotFound(f"no webhook delivery {delivery_id}")
    return row


def deliveries(conn, endpoint_id: str, limit=50, offset=0) -> tuple[list[dict], int]:
    sql = (
        "SELECT * FROM webhook_deliveries WHERE endpoint_id = ?"
        " ORDER BY created_at DESC, rowid DESC"
    )
    return db.page(conn, sql, (endpoint_id,), limit, offset)


def due(conn, now: str, limit=50) -> list[dict]:
    return db.many(
        conn,
        "SELECT * FROM webhook_deliveries WHERE status = 'pending' AND next_attempt_at <= ?"
        " ORDER BY next_attempt_at, rowid LIMIT ?",
        (now, limit),
    )


def mark(conn, delivery_id: str, **values) -> dict:
    db.update(conn, "webhook_deliveries", delivery_id, values)
    return get_delivery(conn, delivery_id)
