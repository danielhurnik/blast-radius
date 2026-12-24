"""Fee plans: a flat part plus a percentage, kept between a minimum and an optional maximum."""

import re

from larkspur import db, util, validate
from larkspur.errors import Conflict, Invalid, NotFound
from larkspur.money import round_minor
from larkspur.services import activity

_CODE = re.compile(r"[a-z][a-z0-9_-]{1,39}")


def _from_row(row: dict) -> dict:
    return {**row, "active": bool(row["active"])}


def list_plans(conn) -> list[dict]:
    """All plans by code, the inactive ones included."""
    return [_from_row(row) for row in db.many(conn, "SELECT * FROM fee_plans ORDER BY code")]


def get_plan(conn, code: str) -> dict:
    """The plan, provided it may still be used for new fees."""
    row = db.one(conn, "SELECT * FROM fee_plans WHERE code = ?", (code,))
    if row is None:
        raise NotFound(f"no fee plan {code}")
    if not row["active"]:
        raise Conflict(f"fee plan {code} is no longer active")
    return _from_row(row)


def save_plan(conn, code: str, data: dict, actor: str) -> dict:
    """Create the plan or replace all of its values."""
    if not _CODE.fullmatch(code):
        raise Invalid("code may have lower-case letters, digits, - and _", field="code")
    plan = {
        "code": code,
        "label": validate.text(data, "label", max_len=80),
        "flat": validate.integer(data, "flat", minimum=0),
        "bps": validate.integer(data, "bps", minimum=0, maximum=10_000),
        "min_fee": validate.integer(data, "min_fee", minimum=0),
        "max_fee": None,
        "active": data.get("active", True),
        "updated_at": util.now(),
    }
    if data.get("max_fee") is not None:
        plan["max_fee"] = validate.integer(data, "max_fee", minimum=plan["min_fee"])
    if not isinstance(plan["active"], bool):
        raise Invalid("active must be true or false", field="active")
    conn.execute(
        """
        INSERT INTO fee_plans (code, label, flat, bps, min_fee, max_fee, active, updated_at)
        VALUES (:code, :label, :flat, :bps, :min_fee, :max_fee, :active, :updated_at)
        ON CONFLICT (code) DO UPDATE SET
            label = excluded.label, flat = excluded.flat, bps = excluded.bps,
            min_fee = excluded.min_fee, max_fee = excluded.max_fee,
            active = excluded.active, updated_at = excluded.updated_at
        """,
        plan,
    )
    activity.record(
        conn,
        actor,
        "fee_plan.saved",
        "fee_plan",
        code,
        **{name: plan[name] for name in ("flat", "bps", "min_fee", "max_fee", "active")},
    )
    return plan


def compute(plan: dict, amount: int) -> int:
    """The fee on an amount, in the minor units of the amount."""
    fee = plan["flat"] + round_minor(amount * plan["bps"] / 10_000)
    fee = max(fee, plan["min_fee"])
    if plan["max_fee"] is not None:
        fee = min(fee, plan["max_fee"])
    return min(fee, amount)


def quote(conn, code: str, amount: int) -> dict:
    """What the plan would take from the amount and what would be left."""
    fee = compute(get_plan(conn, code), amount)
    return {"plan": code, "amount": amount, "fee": fee, "net": amount - fee}
