from larkspur import util, validate
from larkspur.errors import Conflict, Invalid
from larkspur.services import accounts, activity, fees, journal, webhooks
from larkspur.store import accounts as account_store
from larkspur.store import transfers as transfer_store


def create(conn, config, data: dict, actor: str) -> dict:
    amount = validate.amount(data)
    memo = validate.text(data, "memo", required=False) or ""
    source = account_store.get(conn, validate.text(data, "from_account"))
    target = account_store.get(conn, validate.text(data, "to_account"))
    if source["id"] == target["id"]:
        raise Invalid("choose two different accounts", field="to_account")
    if source["currency"] != target["currency"]:
        raise Invalid("both accounts must have the same currency", field="to_account")

    plan_code = _plan_code(config, data, target)
    fee = fees.compute(fees.get_plan(conn, plan_code), amount) if plan_code else 0
    accounts.ensure_available(conn, source, amount)

    lines = [(source["id"], -amount)]
    if amount > fee:
        lines.append((target["id"], amount - fee))
    if fee:
        lines.append((account_store.system(conn, "fees", source["currency"])["id"], fee))

    transfer_id = util.new_id("tr")
    entry = journal.post(conn, "transfer", lines, memo, actor, ref=transfer_id)
    transfer = {
        "id": transfer_id,
        "from_account": source["id"],
        "to_account": target["id"],
        "amount": amount,
        "fee": fee,
        "currency": source["currency"],
        "fee_plan": plan_code,
        "memo": memo,
        "entry_id": entry["id"],
        "status": "posted",
        "created_by": actor,
        "created_at": util.now(),
    }
    transfer_store.add(conn, transfer)
    _announce(conn, "transfer.created", transfer, actor)
    return transfer


def _plan_code(config, data: dict, target: dict) -> str | None:
    if data.get("fee_plan") is None:
        return config.get("fees.default_plan") if target["kind"] == "seller" else None
    return validate.text(data, "fee_plan", required=False)


def reverse(conn, transfer_id: str, actor: str) -> dict:
    transfer = transfer_store.get(conn, transfer_id)
    if transfer["status"] != "posted":
        raise Conflict(f"transfer {transfer_id} has already been reversed")
    journal.reverse(conn, transfer["entry_id"], actor)
    transfer_store.set_status(conn, transfer_id, "reversed")
    transfer = transfer_store.get(conn, transfer_id)
    _announce(conn, "transfer.reversed", transfer, actor)
    return transfer


def _announce(conn, event: str, transfer: dict, actor: str) -> None:
    # the activity log and the webhooks happen to use the same names here
    detail = {name: transfer[name] for name in ("amount", "fee", "currency")}
    activity.record(conn, actor, event, "transfer", transfer["id"], **detail)
    webhooks.emit(conn, event, transfer)
