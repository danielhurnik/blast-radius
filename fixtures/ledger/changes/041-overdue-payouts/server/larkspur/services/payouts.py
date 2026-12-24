import secrets

from larkspur import money, util, validate
from larkspur.errors import Conflict, Forbidden, Invalid
from larkspur.services import accounts, activity, fees, fx, journal, notify, webhooks
from larkspur.store import accounts as account_store
from larkspur.store import payouts as payout_store


def quote(conn, config, account: dict, amount: int, target: str) -> dict:
    source = account["currency"]
    plan = fees.get_plan(conn, config.get("fees.payout_plan"))
    fee = fees.compute(plan, amount)
    net = amount - fee
    rate, margin, payout_amount = None, 0, net
    if target != source:
        rate = fx.get_rate(conn, source, target)
        converted = fx.convert(net, rate, source, target)
        markup = config.get("payouts.fx_markup_bps")
        margin = money.round_minor(converted * markup, 10_000)
        payout_amount = converted - margin
    return {
        "amount": amount,
        "currency": source,
        "fee": fee,
        "net": net,
        "target_currency": target,
        "rate": None if rate is None else str(rate),
        "margin": margin,
        "payout_amount": payout_amount,
    }


def make_reference() -> str:
    return f"LK{secrets.randbelow(10**8):08d}"


def _unused_reference(conn) -> str:
    reference = make_reference()
    while payout_store.by_reference(conn, reference):
        reference = make_reference()
    return reference


def request(conn, config, data: dict, actor: str) -> dict:
    account = account_store.get(conn, validate.text(data, "account_id"))
    if account["kind"] != "seller":
        raise Invalid("payouts are made from seller accounts only", field="account_id")
    amount = validate.amount(data)
    minimum = config.get("payouts.minimum")
    if amount < minimum:
        smallest = money.format_amount(minimum, account["currency"])
        raise Invalid(f"the smallest payout is {smallest}", field="amount", code="below_minimum")
    target = validate.currency(data, "target_currency", default=account["currency"])
    beneficiary = validate.text(data, "beneficiary", max_len=70)
    bank_account = validate.text(data, "bank_account", max_len=42)
    accounts.ensure_available(conn, account, amount)

    figures = quote(conn, config, account, amount, target)
    # The net is not a column; it is always amount - fee.
    del figures["net"]
    if figures["payout_amount"] <= 0:
        raise Invalid("nothing would be left after the fee", field="amount")
    created = util.now()
    payout = {
        "id": util.new_id("po"),
        "account_id": account["id"],
        **figures,
        "beneficiary": beneficiary,
        "bank_account": bank_account,
        "reference": _unused_reference(conn),
        "status": "requested",
        "created_by": actor,
        "created_at": created,
        "updated_at": created,
    }
    payout_store.add(conn, payout)
    activity.record(
        conn, actor, "payout.requested", "payout", payout["id"],
        reference=payout["reference"], amount=amount, currency=account["currency"],
    )
    notify.send(
        conn, "payout_requested", "approver",
        reference=payout["reference"],
        amount=(amount, account["currency"]),
        account=account["name"],
    )
    return payout_store.get(conn, payout["id"])


def _approval_lines(conn, payout: dict) -> list[tuple[str, int]]:
    source, target = payout["currency"], payout["target_currency"]

    def system(kind: str, currency: str) -> str:
        return account_store.system(conn, kind, currency)["id"]

    lines = [
        (payout["account_id"], -payout["amount"]),
        (system("fees", source), payout["fee"]),
    ]
    if source != target:
        lines += [
            (system("fx", source), payout["amount"] - payout["fee"]),
            (system("fx", target), -(payout["payout_amount"] + payout["margin"])),
            (system("fees", target), payout["margin"]),
        ]
    lines.append((system("clearing", target), payout["payout_amount"]))
    return [(account_id, amount) for account_id, amount in lines if amount]


def approve(conn, config, payout_id: str, user: dict) -> dict:
    payout = payout_store.get(conn, payout_id)
    if payout["status"] != "requested":
        raise Conflict(f"payout is already {payout['status']}")
    limit = config.get(f"payouts.approval_limit.{payout['currency']}", None)
    large = limit is None or payout["amount"] >= limit
    if large and user["email"] == payout["created_by"]:
        raise Forbidden("a payout this large needs a second person", code="self_approval")
    account = account_store.get(conn, payout["account_id"])
    accounts.ensure_available(conn, account, payout["amount"])

    entry = journal.post(
        conn, "payout", _approval_lines(conn, payout),
        f"Payout {payout['reference']}", user["email"], ref=payout_id,
    )
    payout = payout_store.patch(
        conn, payout_id, status="approved", approved_by=user["email"], entry_id=entry["id"]
    )
    activity.record(conn, user["email"], "payout.approved", "payout", payout_id)
    webhooks.emit(conn, "payout.approved", payout)
    return payout


def cancel(conn, payout_id: str, actor: str) -> dict:
    payout = payout_store.get(conn, payout_id)
    if payout["status"] != "requested":
        raise Conflict(f"a payout that is {payout['status']} cannot be cancelled")
    payout = payout_store.patch(conn, payout_id, status="cancelled")
    activity.record(conn, actor, "payout.cancelled", "payout", payout_id)
    webhooks.emit(conn, "payout.cancelled", payout)
    return payout


def is_overdue(config, payout: dict) -> bool:
    """Whether the bank has had the payout for more than payouts.overdue_days."""
    # Nothing changes a payout between sending it and hearing from the bank.
    sent_at = payout["updated_at"]
    limit = util.shift(util.now(), -config.get("payouts.overdue_days") * 86_400)
    return payout["status"] == "sent" and sent_at < limit


def mark_paid(conn, payout_id: str, actor: str) -> dict:
    payout = payout_store.get(conn, payout_id)
    if payout["status"] != "sent":
        raise Conflict(f"a payout that is {payout['status']} cannot be marked as paid")
    currency, amount = payout["target_currency"], payout["payout_amount"]
    clearing = account_store.system(conn, "clearing", currency)
    bank = account_store.system(conn, "cash", currency)
    journal.post(
        conn, "payout", [(clearing["id"], -amount), (bank["id"], amount)],
        f"Payout {payout['reference']} paid", actor, ref=payout_id,
    )
    payout = payout_store.patch(conn, payout_id, status="paid")
    activity.record(conn, actor, "payout.paid", "payout", payout_id)
    webhooks.emit(conn, "payout.paid", payout)
    return payout


def mark_failed(conn, payout_id: str, reason: str, actor: str) -> dict:
    payout = payout_store.get(conn, payout_id)
    if payout["status"] not in ("approved", "sent"):
        raise Conflict(f"a payout that is {payout['status']} cannot fail")
    journal.reverse(conn, payout["entry_id"], actor, f"Payout {payout['reference']} failed")
    payout = payout_store.patch(conn, payout_id, status="failed", failure_reason=reason)
    activity.record(conn, actor, "payout.failed", "payout", payout_id, reason=reason)
    notify.send(
        conn, "payout_failed", "clerk",
        reference=payout["reference"],
        amount=(payout["payout_amount"], payout["target_currency"]),
        reason=reason,
    )
    webhooks.emit(conn, "payout.failed", payout)
    return payout
