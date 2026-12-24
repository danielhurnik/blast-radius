import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta, timezone

TS = "%Y-%m-%dT%H:%M:%SZ"


def now():
    return datetime.now(timezone.utc).strftime(TS)


def today():
    return now()[:10]


def shift(ts, seconds):
    return (datetime.strptime(ts, TS) + timedelta(seconds=seconds)).strftime(TS)


def add_days(day, n):
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def month_bounds(period):
    first = date.fromisoformat(period + "-01")
    y, m = (first.year + 1, 1) if first.month == 12 else (first.year, first.month + 1)
    return first.isoformat(), date(y, m, 1).isoformat()


def prev_period(day):
    return add_days(day[:7] + "-01", -1)[:7]


def fmt_date(day):
    y, m, d = day[:10].split("-")
    return f"{d}.{m}.{y}"


def new_id(prefix):
    return f"{prefix}_{secrets.token_hex(6)}"


def clean(s):
    return " ".join(s.split())


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm_ref(s):
    # banks cut references into groups of four and add their own punctuation
    return re.sub(r"[^A-Z0-9]", "", fold(s).upper())
