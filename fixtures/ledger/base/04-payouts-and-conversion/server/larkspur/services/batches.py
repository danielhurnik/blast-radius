import csv
import io

from larkspur import money, util
from larkspur.errors import Conflict
from larkspur.services import activity, notify
from larkspur.store import payouts as payout_store

CSV_HEADER = ("reference", "beneficiary", "bank_account", "amount", "currency")


def build(conn, currency: str, day: str, actor: str) -> dict | None:
    waiting = payout_store.waiting(conn, currency)
    if not waiting:
        return None
    total = sum(payout["payout_amount"] for payout in waiting)
    batch_id = util.new_id("pb")
    payout_store.add_batch(conn, {
        "id": batch_id,
        "run_date": day,
        "currency": currency,
        "status": "open",
        "payout_count": len(waiting),
        "total": total,
        "created_by": actor,
        "created_at": util.now(),
    })
    for payout in waiting:
        payout_store.patch(conn, payout["id"], batch_id=batch_id)
    activity.record(
        conn, actor, "batch.created", "batch", batch_id,
        currency=currency, count=len(waiting), total=total,
    )
    notify.send(
        conn, "batch_ready", "approver",
        count=len(waiting),
        total=money.format_amount(total, currency),
        run_date=util.fmt_date(day),
    )
    return payout_store.get_batch(conn, batch_id)


def send(conn, batch_id: str, actor: str) -> dict:
    batch = payout_store.get_batch(conn, batch_id)
    if batch["status"] != "open":
        raise Conflict(f"batch is already {batch['status']}")
    # A payout can fail between building and sending; it stays in the batch but is not sent.
    going = [p for p in payout_store.in_batch(conn, batch_id) if p["status"] == "approved"]
    for payout in going:
        payout_store.patch(conn, payout["id"], status="sent")
    payout_store.patch_batch(
        conn, batch_id,
        status="sent",
        sent_at=util.now(),
        payout_count=len(going),
        total=sum(payout["payout_amount"] for payout in going),
    )
    activity.record(conn, actor, "batch.sent", "batch", batch_id, count=len(going))
    settle_if_done(conn, batch_id, actor)
    return payout_store.get_batch(conn, batch_id)


def _plain_amount(amount: int, currency: str) -> str:
    whole, rest = divmod(amount, money.minor_units(currency))
    decimals = money.EXPONENTS[currency]
    return f"{whole}.{rest:0{decimals}d}" if decimals else str(whole)


def export_csv(conn, batch_id: str) -> str:
    payout_store.get_batch(conn, batch_id)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for payout in payout_store.in_batch(conn, batch_id):
        if payout["status"] == "failed":
            continue
        writer.writerow([
            payout["reference"],
            # The bank's import accepts plain ASCII names only.
            util.fold(payout["beneficiary"]),
            payout["bank_account"],
            _plain_amount(payout["payout_amount"], payout["target_currency"]),
            payout["target_currency"],
        ])
    return out.getvalue()


def settle_if_done(conn, batch_id: str | None, actor: str) -> None:
    if batch_id is None:
        return
    if payout_store.get_batch(conn, batch_id)["status"] != "sent":
        return
    if any(payout["status"] == "sent" for payout in payout_store.in_batch(conn, batch_id)):
        return
    payout_store.patch_batch(conn, batch_id, status="settled")
    activity.record(conn, actor, "batch.settled", "batch", batch_id)
