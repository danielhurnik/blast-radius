from larkspur import db, money, util
from larkspur.store import users as user_store

TEMPLATES = {
    "payout_requested": {
        "en": (
            "Payout {reference} is waiting for approval",
            "Seller {account} has asked for a payout of {amount}.",
        ),
        "cs": (
            "Výplata {reference} čeká na schválení",
            "Prodejce {account} žádá o výplatu {amount}.",
        ),
    },
    "payout_failed": {
        "en": (
            "Payout {reference} failed",
            "The bank returned the payout of {amount}. Reason: {reason}.",
        ),
        "cs": (
            "Výplata {reference} se nezdařila",
            "Banka vrátila výplatu {amount}. Důvod: {reason}.",
        ),
    },
    "batch_ready": {
        "en": (
            "The payout batch for {run_date} is ready",
            "Payouts: {count}, {total} in total. Please check the batch and send it.",
        ),
        "cs": (
            "Dávka výplat na {run_date} je připravena",
            "Počet výplat: {count}, celkem {total}. Zkontrolujte ji a odešlete.",
        ),
    },
    "recon_open_lines": {
        "en": (
            "Open lines in bank file {filename}",
            "Lines that need a decision: {count}.",
        ),
        "cs": (
            "Nespárované řádky ve výpisu {filename}",
            "Počet řádků, které je potřeba dořešit: {count}.",
        ),
    },
    "holds_expired": {
        "en": ("Holds have expired", "Holds released ({count}): {holds}."),
        "cs": ("Vypršela platnost blokací", "Uvolněné blokace ({count}): {holds}."),
    },
    "job_failed": {
        "en": (
            "Job {job} failed",
            "Error: {error}. No further message is sent while it keeps failing.",
        ),
        "cs": (
            "Úloha {job} selhala",
            "Chyba: {error}. Dokud bude selhávat, další upozornění nepřijde.",
        ),
    },
}


def _text(value, locale: str) -> str:
    if isinstance(value, tuple):
        return money.format_amount(*value, locale)
    if isinstance(value, list):
        return "; ".join(" ".join(_text(part, locale) for part in row) for row in value)
    return str(value)


def render(template: str, locale: str, values: dict) -> tuple[str, str]:
    texts = TEMPLATES[template]
    if locale not in texts:
        locale = "en"
    subject, body = texts[locale]
    shown = {name: _text(value, locale) for name, value in values.items()}
    return subject.format(**shown), body.format(**shown)


def send(conn, template: str, role: str, **values) -> int:
    """Notify everybody who has the role, each in their own language.

    Amounts are written differently in each language, so pass them as (amount, currency) and not
    as text. A list has one row of values per item.
    """
    users = user_store.with_role(conn, role)
    for user in users:
        subject, body = render(template, user["locale"], values)
        db.insert(conn, "notifications", {
            "id": util.new_id("ntf"),
            "user_id": user["id"],
            "template": template,
            "subject": subject,
            "body": body,
            "created_at": util.now(),
        })
    return len(users)


def unread(conn, user_id: str) -> list[dict]:
    return db.many(
        conn,
        "SELECT id, template, subject, body, read_at, created_at FROM notifications"
        " WHERE user_id = ? AND read_at IS NULL ORDER BY created_at DESC, rowid DESC",
        (user_id,),
    )


def mark_read(conn, user_id: str, notification_id: str) -> None:
    conn.execute(
        "UPDATE notifications SET read_at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL",
        (util.now(), notification_id, user_id),
    )


def unmailed(conn, limit: int = 100) -> list[dict]:
    return db.many(
        conn,
        "SELECT n.*, u.email FROM notifications n JOIN users u ON u.id = n.user_id"
        " WHERE n.read_at IS NULL AND n.mailed_at IS NULL AND u.active = 1"
        " ORDER BY n.created_at, n.rowid LIMIT ?",
        (limit,),
    )


def mark_mailed(conn, notification_id: str) -> None:
    db.update(conn, "notifications", notification_id, {"mailed_at": util.now()})
