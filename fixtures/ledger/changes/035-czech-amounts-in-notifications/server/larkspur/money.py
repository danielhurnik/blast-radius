"""Amounts are integers in minor units: 123450 EUR is 1,234.50 €."""

import re

from larkspur.errors import Invalid

EXPONENTS = {"EUR": 2, "CZK": 2, "GBP": 2, "USD": 2, "JPY": 0}
SYMBOLS = {"EUR": "€", "CZK": "Kč", "GBP": "£", "USD": "$", "JPY": "¥"}

# Between thousands and before the decimals, by language. The Czech space is a non-breaking one.
SEPARATORS = {"en": (",", "."), "cs": ("\u00a0", ",")}

_AMOUNT = re.compile(r"([+-]?)([0-9]+)(?:[.,]([0-9]+))?")


def minor_units(currency: str) -> int:
    """How many minor units make one unit of the currency."""
    if currency not in EXPONENTS:
        raise Invalid(f"unknown currency {currency}", field="currency")
    return 10 ** EXPONENTS[currency]


def round_minor(numerator: int, denominator: int) -> int:
    """Round numerator / denominator to whole minor units, an exact half away from zero.

    Both are integers on purpose: with floats, 100 * 1.005 is less than 100.5.
    """
    whole, rest = divmod(abs(numerator), denominator)
    if 2 * rest >= denominator:
        whole += 1
    return -whole if numerator < 0 else whole


def format_amount(amount: int, currency: str, locale: str = "en") -> str:
    """The amount as people read it, with thousands separators and the symbol."""
    thousands, decimal_mark = SEPARATORS[locale]
    whole, rest = divmod(abs(amount), minor_units(currency))
    text = f"{whole:,}".replace(",", thousands)
    decimals = EXPONENTS[currency]
    if decimals:
        text += f"{decimal_mark}{rest:0{decimals}d}"
    sign = "-" if amount < 0 else ""
    return f"{sign}{text} {SYMBOLS[currency]}"


def parse_amount(text: str, currency: str) -> int:
    """Read an amount written by a person or a bank.

    Spaces may separate thousands, the decimal mark is a comma or a point.
    """
    units = minor_units(currency)
    decimals = EXPONENTS[currency]
    match = _AMOUNT.fullmatch("".join(text.split()))
    if match is None:
        raise Invalid(f"{text!r} is not an amount", field="amount")
    sign, whole, fraction = match.groups(default="")
    if len(fraction) > decimals:
        raise Invalid(f"{text!r} has too many decimal places for {currency}", field="amount")
    amount = int(whole) * units + int(fraction.ljust(decimals, "0") or 0)
    return -amount if sign == "-" else amount
