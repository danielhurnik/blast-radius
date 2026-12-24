import re
from datetime import date

from larkspur import money, util
from larkspur.errors import Invalid

_WHOLE = re.compile(r"-?[0-9]+")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PERIOD = re.compile(r"[12][0-9]{3}-(0[1-9]|1[0-2])")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+")


def text(data: dict, field: str, required: bool = True, max_len: int = 200) -> str | None:
    value = data.get(field)
    if value is not None and not isinstance(value, str):
        raise Invalid(f"{field} must be text", field=field)
    value = util.clean(value or "")
    if not value:
        if required:
            raise Invalid(f"{field} is required", field=field)
        return None
    if len(value) > max_len:
        raise Invalid(f"{field} may have at most {max_len} characters", field=field)
    return value


def _whole(value) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and _WHOLE.fullmatch(value.strip()):
        return int(value)
    return None


def integer(
    data: dict,
    field: str,
    minimum: int | None = None,
    maximum: int | None = None,
    default: int | None = None,
) -> int:
    value = data.get(field)
    if value is None or value == "":
        if default is None:
            raise Invalid(f"{field} is required", field=field)
        return default
    number = _whole(value)
    if number is None:
        raise Invalid(f"{field} must be a whole number", field=field)
    if minimum is not None and number < minimum:
        raise Invalid(f"{field} must be at least {minimum}", field=field)
    if maximum is not None and number > maximum:
        raise Invalid(f"{field} must be at most {maximum}", field=field)
    return number


def amount(data: dict, field: str = "amount") -> int:
    number = _whole(data.get(field))
    if number is None or number <= 0:
        raise Invalid(f"{field} must be a positive whole number", field=field)
    return number


def currency(data: dict, field: str = "currency", default: str | None = None) -> str:
    code = (text(data, field, required=default is None) or default).upper()
    if code not in money.EXPONENTS:
        raise Invalid(f"unknown currency {code}", field=field)
    return code


def day(data: dict, field: str, default: str | None = None) -> str | None:
    value = text(data, field, required=False)
    if value is None:
        return default
    try:
        if not _DAY.fullmatch(value):
            raise ValueError(value)
        date.fromisoformat(value)
    except ValueError:
        raise Invalid(f"{field} must be a date like 2025-03-31", field=field) from None
    return value


def period(value: str) -> str:
    if not _PERIOD.fullmatch(value or ""):
        raise Invalid("period must be a month like 2025-03", field="period")
    return value


def choice(data: dict, field: str, options, default: str | None = None) -> str:
    value = text(data, field, required=default is None) or default
    if value not in options:
        raise Invalid(f"{field} must be one of {', '.join(options)}", field=field)
    return value


def email(data: dict, field: str = "email", required: bool = True) -> str | None:
    value = text(data, field, required=required)
    if value is None:
        return None
    if not _EMAIL.fullmatch(value):
        raise Invalid(f"{field} must be an e-mail address", field=field)
    return value.lower()
