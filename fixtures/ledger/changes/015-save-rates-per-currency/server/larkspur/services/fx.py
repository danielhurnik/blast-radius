from decimal import Decimal, InvalidOperation

from larkspur import db, money, util
from larkspur.errors import Conflict, Invalid
from larkspur.services import activity

BASE = "EUR"


def _per_base(conn, currency: str, day: str) -> float:
    if currency == BASE:
        return 1.0
    rate = db.scalar(
        conn,
        "SELECT rate FROM fx_rates WHERE quote = ? AND day <= ? ORDER BY day DESC LIMIT 1",
        (currency, day),
    )
    if rate is None:
        raise Conflict(f"no exchange rate for {currency} on or before {day}", code="rate_missing")
    return float(rate)


def get_rate(conn, source: str, target: str, day: str | None = None) -> float:
    if source == target:
        return 1.0
    day = day or util.today()
    return _per_base(conn, target, day) / _per_base(conn, source, day)


def convert(amount: int, rate: float, source: str, target: str) -> int:
    # The rate as it is shown and stored, as an exact fraction: 1.0825 is 433 / 400.
    top, bottom = Decimal(str(rate)).as_integer_ratio()
    return money.round_minor(
        amount * top * money.minor_units(target), bottom * money.minor_units(source)
    )


def _check_rate(currency: str, value) -> str:
    money.minor_units(currency)
    if currency == BASE:
        raise Invalid(f"{BASE} is the base currency and has no rate", field="rates")
    text = str(value).strip()
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise Invalid(f"rate for {currency} is not a number", field="rates") from None
    if not number.is_finite() or number <= 0:
        raise Invalid(f"rate for {currency} must be positive", field="rates")
    return text


def save_rates(conn, day: str, rates: dict, actor: str) -> list[dict]:
    """Set these rates for the day. Currencies that are not given keep theirs."""
    if not rates:
        raise Invalid("at least one rate is needed", field="rates")
    checked = {quote: _check_rate(quote, value) for quote, value in rates.items()}
    for quote, rate in checked.items():
        conn.execute(
            "INSERT INTO fx_rates (day, quote, rate) VALUES (?, ?, ?)"
            " ON CONFLICT (day, quote) DO UPDATE SET rate = excluded.rate",
            (day, quote, rate),
        )
    activity.record(conn, actor, "rates.saved", "rates", day, **checked)
    return db.many(
        conn, "SELECT day, quote, rate FROM fx_rates WHERE day = ? ORDER BY quote", (day,)
    )


def import_csv(conn, text: str, actor: str) -> int:
    days: dict[str, dict[str, str]] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        cells = [cell.strip() for cell in line.split(";")]
        if not any(cells) or (number == 1 and cells[0].lower() == "day"):
            continue
        if len(cells) != 3:
            raise Invalid(f"line {number}: expected day;currency;rate", field="rates")
        day, currency, rate = cells
        try:
            day = util.add_days(day, 0)
        except ValueError:
            raise Invalid(f"line {number}: {day} is not a date", field="day") from None
        days.setdefault(day, {})[currency.upper()] = rate
    for day in sorted(days):
        save_rates(conn, day, days[day], actor)
    return sum(len(rates) for rates in days.values())


def latest(conn) -> list[dict]:
    return db.many(
        conn,
        "SELECT r.day, r.quote, r.rate FROM fx_rates r"
        " JOIN (SELECT quote, MAX(day) AS day FROM fx_rates GROUP BY quote) m"
        " ON m.quote = r.quote AND m.day = r.day ORDER BY r.quote",
    )
