import logging
import smtplib
from email.message import EmailMessage

from larkspur import util
from larkspur.services import notify, webhooks
from larkspur.store import webhooks as webhook_store

log = logging.getLogger(__name__)


def push_webhooks(conn, config, day: str) -> str:
    due = webhook_store.due(conn, util.now())
    delivered = sum(webhooks.deliver(conn, config, delivery) for delivery in due)
    return f"{delivered} of {len(due)} delivered"


def _message(sender: str, row: dict) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = row["email"]
    message["Subject"] = row["subject"]
    message.set_content(row["body"])
    return message


def send_mail(conn, config, day: str) -> str:
    settings = config.get("notifications")
    if not settings["mail_enabled"]:
        return "mail is off"
    rows = notify.unmailed(conn)
    if not rows:
        return "0 mails sent"

    sent = 0
    with smtplib.SMTP(settings["smtp_host"], settings["smtp_port"], timeout=20) as smtp:
        if settings["smtp_user"]:
            smtp.starttls()
            smtp.login(settings["smtp_user"], settings.get("smtp_password", ""))
        for row in rows:
            try:
                smtp.send_message(_message(settings["mail_from"], row))
            except smtplib.SMTPServerDisconnected as exc:
                if not sent:
                    raise
                # Failing now would undo the marks, and the mails already sent would go out again.
                log.warning("mail server hung up at %s: %s", row["id"], exc)
                break
            except smtplib.SMTPException as exc:
                log.warning("mail server rejected %s: %s", row["id"], exc)
                continue
            notify.mark_mailed(conn, row["id"])
            sent += 1
    return f"{sent} of {len(rows)} mails sent"
