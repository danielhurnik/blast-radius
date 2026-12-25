"""Masks what looks like a secret, so that it is never embedded, stored, shown or given to a model.

Whole files are masked before they are parsed or cut into chunks. Line breaks stay where they are, because every
citation is a line number. When in doubt a value is masked: a lost label costs less than a stored password.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
    # Base64, and whatever quotes, escapes and commas a key in source code has around it.
    r"((?:(?!-----)[A-Za-z0-9+/=\s\"'\\,:#*.()-]){40,})"
)
_KEY_MATERIAL = re.compile(r"[A-Za-z0-9+/]{40}")
_KEY_WORDS = re.compile(r"\\[nrt]|[A-Za-z0-9+/=]+(?:[ :,.-]+[A-Za-z0-9+/=]+)*")


@dataclass(frozen=True, slots=True)
class _Rule:
    kind: str
    hints: tuple[str, ...]
    """Every match contains one of these. Looking for plain text first makes scrubbing many times faster."""
    pattern: re.Pattern[str]
    """What the group ``secret`` matches is replaced."""


def _shape(kind: str, hints: str, pattern: str) -> _Rule:
    return _Rule(kind, tuple(hints.split()), re.compile(pattern, re.ASCII))


_SHAPES = (
    _shape("aws_key", "akia asia", r"\b(?P<secret>(?:AKIA|ASIA)[0-9A-Z]{16})\b"),
    _shape("github_token", "ghp_ gho_ ghu_ ghs_ ghr_", r"\b(?P<secret>gh[pousr]_[A-Za-z0-9]{30,})"),
    _shape("github_token", "github_pat_", r"(?P<secret>github_pat_\w{30,})"),
    _shape("slack_token", "xox xapp-", r"\b(?P<secret>(?:xox[a-z]|xapp)-[\w-]{10,})"),
    _shape("slack_token", "hooks.slack.com", r"hooks\.slack\.com/services/(?P<secret>[\w/]{20,})"),
    _shape("stripe_key", "k_live_ k_test_ whsec_", r"\b(?P<secret>(?:[rs]k_(?:live|test)|whsec)_[\w+/=]{16,})"),
    _shape("jwt", "eyj", r"\b(?P<secret>eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]*)"),
    # Without a digit and a capital, `sk-` is the start of a CSS class.
    _shape("api_key", "sk-", r"(?<![\w-])(?P<secret>sk-(?=[\w-]*\d)(?=[\w-]*[A-Z])[\w-]{20,})"),
    _shape("api_key", "aiza", r"\b(?P<secret>AIza[\w-]{35,})"),
    _shape("token", "glpat- npm_", r"\b(?P<secret>glpat-[\w-]{20,}|npm_[A-Za-z0-9]{36})"),
    # https://user:password@host, except for the way documentation writes it.
    _shape("password", "://", r"://[^\s:/@\"'<>{}$]{0,64}:(?!pass(?:word)?@)(?P<secret>[^\s/@\"'<>{}$]{3,})@"),
)
_NAMES = {
    "password": (("passw", "passphrase", "pwd"), r"password|passwd|passphrase|pwd"),
    "api_key": (("api", "access"), r"(?:api|access)[_-]?key"),
    "secret": (("secret", "private", "sign", "encrypt"), r"secret(?:[_-]?key)?|(?:private|signing|encryption)[_-]?key"),
    "token": (("token",), r"token"),
}
# `password =`, `"password":`, `config["password"] =`, `password2=`, and with a type: `password: str =`.
_QUOTED = (
    r"\d*[\"'\]?!]{0,3}\s*(?::\s*[\w.\[\]| ]{1,40}=|=>|:=|=|:)\s*[bru]{0,2}"
    r"(?P<quote>[\"'`])(?P<secret>(?:\\.|(?!(?P=quote))[^\\\n]){6,})(?P=quote)"
)
_ASSIGNED = tuple(
    _Rule(kind, hints, re.compile(rf"(?:{name}){_QUOTED}", re.ASCII | re.IGNORECASE))
    for kind, (hints, name) in _NAMES.items()
)
# Settings need no quotes. A value of letters only is more often a word like `required` than a password.
_PLAIN = r"\d*[ \t]*[:=][ \t]*(?P<secret>(?![a-z]+(?!\S))[^\s\"'#][^\s#]{5,})[ \t]*(?:#.*)?$"
_SETTINGS = frozenset({"yaml", "ini", "toml", "dockerfile", "shell", "text"})
_UNQUOTED = tuple(
    _Rule(
        kind,
        hints,
        re.compile(rf"^[ \t]*(?:- +)?(?:\w+ +)?[\w.-]*?(?:{name}){_PLAIN}", re.ASCII | re.IGNORECASE | re.MULTILINE),
    )
    for kind, (hints, name) in _NAMES.items()
)

_NO_SECRET = re.compile(
    r"""
    .*\s | .*[^\x00-\x7f]                             # a sentence, or a word of a translation
    | [A-Z][a-z]+\Z                                   # a label: "Password"
    | [<{%(\[] | \$[A-Za-z_] | .*\$[{(]               # a placeholder: <token>, {token}, %(token)s, $TOKEN, ${TOKEN}
    | \w+:// | [~.]{0,2}/(?![\w+/=]{30,}\Z)           # an address or a path
    | [A-Z]+(?:_[A-Z]+)+\Z | [a-z_]+(?:\.[a-z_]+)+\Z  # the name of a variable or of a setting
    | .*\[REDACTED:                                   # masked before
    """,
    re.VERBOSE,
)


def scrub(text: str, language: str) -> tuple[str, int]:
    """``text`` with every secret replaced by ``[REDACTED:<kind>]``, and the number of secrets."""
    text, total = _mask_private_keys(text)
    lowered = text.lower()
    for rule in (*_SHAPES, *_ASSIGNED, *(_UNQUOTED if language in _SETTINGS else ())):
        if any(hint in lowered for hint in rule.hints):
            text, count = _mask(text, rule)
            total += count
    return text, total


def _mask(text: str, rule: _Rule) -> tuple[str, int]:
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        if _NO_SECRET.match(match["secret"]):
            return match[0]
        count += 1
        start, end = (position - match.start() for position in match.span("secret"))
        return f"{match[0][:start]}[REDACTED:{rule.kind}]{match[0][end:]}"

    return rule.pattern.sub(replace, text), count


def _mask_private_keys(text: str) -> tuple[str, int]:
    count = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal count
        if not _KEY_MATERIAL.search(match[1]):  # code that looks for the marker, not a key
            return match[0]
        count += 1
        marker = "[REDACTED:private_key]"

        def blank(words: re.Match[str]) -> str:
            """The marker takes the place of the first words, the rest goes. Quotes and line breaks stay."""
            nonlocal marker
            if words[0][0] == "\\" or not any(character.isalnum() for character in words[0]):
                return words[0]
            shown, marker = marker, ""
            return shown

        return match[0][: match.start(1) - match.start()] + _KEY_WORDS.sub(blank, match[1])

    return _PRIVATE_KEY.sub(replace, text), count
