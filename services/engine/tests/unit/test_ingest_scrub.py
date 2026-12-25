"""What counts as a secret, what does not, and that masking never moves a line."""

from __future__ import annotations

import time

import pytest

from blast_radius.ingest.scrub import scrub

# Put together from pieces, so that no scanner takes this file for a leak.
KEY_LINES = [
    "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj",
    "MzEfYyjiWA4R4/M2bS1GB4t7NXp98C3S",
    "Qw==",
]
BEGIN = "-----BEGIN {}PRIVATE KEY-----"
END = "-----END {}PRIVATE KEY-----"
DIGITS = "0123456789"
LETTERS = "abcdefghijklmnopqrstuvwxyz"


def masked(text: str, language: str = "python") -> str:
    """The text after scrubbing. Checks what has to be true for every text."""
    result, count = scrub(text, language)
    assert result.count("\n") == text.count("\n")
    assert count == result.count("[REDACTED:")
    assert scrub(result, language) == (result, 0)
    return result


# -- shapes ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("secret", "kind"),
    [
        ("AKIA" + "IOSFODNN7EXAMPLE", "aws_key"),
        ("ghp_" + LETTERS + DIGITS, "github_token"),
        ("github_pat_" + LETTERS.upper() + "_" + DIGITS, "github_token"),
        ("xoxb" + "-1234567890-abcdefghij", "slack_token"),
        ("sk_live_" + LETTERS, "stripe_key"),
        ("rk_test_" + LETTERS, "stripe_key"),
        ("whsec_" + LETTERS, "stripe_key"),
        ("sk-" + "proj-Ab1" + LETTERS, "api_key"),
        ("AIza" + "SyA-" + LETTERS + "_12345", "api_key"),
        ("glpat-" + "Ab1-" + LETTERS, "token"),
        ("eyJ" + "hbGciOiJIUzI1NiJ9" + ".eyJ" + "zdWIiOiIxMjM0In0" + ".c2lnbmF0dXJl", "jwt"),
    ],
)
def test_keys_are_known_by_their_shape_wherever_they_stand(secret: str, kind: str) -> None:
    for before, after in (
        ("client = connect('", "')"),
        ("# see ", " in the wiki"),
        ("x=", "\n"),
        ("https://a.example/?k=", "&b=1"),
    ):
        assert masked(before + secret + after) == f"{before}[REDACTED:{kind}]{after}"


def test_a_webhook_address_is_masked_where_the_secret_begins() -> None:
    address = "https://hooks.slack.com/services/"
    assert masked(address + "T0000/B0000/" + LETTERS) == address + "[REDACTED:slack_token]"


def test_a_password_inside_an_address_is_masked() -> None:
    assert masked('DB = "postgresql://shop:Kx7-tulip@db:5432/shop"') == (
        'DB = "postgresql://shop:[REDACTED:password]@db:5432/shop"'
    )
    for harmless in ("http://user:pass@host/", "http://localhost:8080/@me", "http://${USER}:${PASSWORD}@host/"):
        assert masked(harmless) == harmless


# -- private keys ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("type_", ["", "RSA ", "OPENSSH ", "ENCRYPTED "])
def test_a_private_key_is_blanked_line_by_line(type_: str) -> None:
    text = "\n".join(["before", BEGIN.format(type_), *KEY_LINES, END.format(type_), "after"])
    assert masked(text, "text").split("\n") == [
        "before",
        BEGIN.format(type_),
        "[REDACTED:private_key]",
        "",
        "",
        END.format(type_),
        "after",
    ]


def test_a_private_key_that_is_cut_off_is_masked_as_well() -> None:
    text = "\n".join([BEGIN.format(""), *KEY_LINES])
    assert not any(line in masked(text, "text") for line in KEY_LINES)


def test_a_private_key_in_source_code_leaves_valid_source_code() -> None:
    in_pieces = "\n".join(["KEY = (", f'    "{BEGIN.format("")}\\n"', *(f'    "{line}\\n"' for line in KEY_LINES), ")"])
    in_one = 'KEY = "' + "\\n".join([BEGIN.format(""), *KEY_LINES, END.format("")]) + '"'
    for text in (in_pieces, in_one):
        result = masked(text)
        compile(result, "keys.py", "exec")
        assert not any(line in result for line in KEY_LINES)


def test_code_that_only_looks_for_a_key_stays_as_it_is() -> None:
    text = f'''def is_key(text: str) -> bool:
    return text.startswith("{BEGIN.format("")}") and text.rstrip().endswith("{END.format("")}")
'''
    assert masked(text) == text


# -- names ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "kind", "after"),
    [
        ('password = "', "password", '"'),
        ("DB_PASSWORD: str = '", "password", "'"),
        ("passwd='", "password", "', user='robin')"),
        ('{"client_secret": "', "secret", '"}'),
        ('config["SECRET_KEY"] = "', "secret", '"'),
        ('app.secret_key = b"', "secret", '"'),
        ("export const apiKey: string | null = '", "api_key", "'"),
        ("const headers = { 'x-api-key': `", "api_key", "` }"),
        ("private refreshToken?: string = '", "token", "'"),
        ("aws_secret_access_key = '", "api_key", "'"),
        ("password2 := `", "password", "`"),
        (":api_token => '", "token", "'"),
    ],
)
def test_a_quoted_value_with_a_telling_name_is_masked(before: str, kind: str, after: str) -> None:
    for value in ("hunter2", "tulip-77/Kx", "it\\'s \\\\ fine\\\"".replace(" ", ""), "swordfish"):
        assert masked(before + value + after) == f"{before}[REDACTED:{kind}]{after}"


@pytest.mark.parametrize(
    "text",
    [
        'password = "Enter your password"',
        '"login.password": "Password"',
        '"login.password": "Heslo"',
        '"login.password": "Přihlašovací"',
        'password = "${DB_PASSWORD}"',
        "password: '$DB_PASSWORD'",
        'api_key = "<your-key>"',
        'token = "{token}"',
        'api_key="OPENAI_API_KEY"',
        'password_label = "login.password"',
        'token = "https://example.com/token"',
        'secret = "/run/secrets/database"',
        "password = request.form['password']",
        "if (typeof options.token === 'string') {",
        'token_type = "bearer-something"',
        'PASSWORD_MIN_LENGTH = "12345678"',
        '<div class="sk-fading-circle sk-circle-container-large">',
        "task-0123456789-ABCDEFGHIJKLMNOP",
        "def login(user: str, password: str) -> Token: ...",
    ],
)
def test_labels_placeholders_and_expressions_stay_readable(text: str) -> None:
    assert masked(text) == text


def test_settings_need_no_quotes_but_code_does() -> None:
    settings = "\n".join(
        [
            "database:",
            "  password: tulip-77   # for the shop",
            "  secret: required",
            "  token: ${{ secrets.TOKEN }}",
            "- API_TOKEN=abc123def",
            "export DB_PASSWORD=tulip-77",
        ]
    )
    assert masked(settings, "yaml").split("\n") == [
        "database:",
        "  password: [REDACTED:password]   # for the shop",
        "  secret: required",
        "  token: ${{ secrets.TOKEN }}",
        "- API_TOKEN=[REDACTED:token]",
        "export DB_PASSWORD=[REDACTED:password]",
    ]
    assert masked("password = make_password2", "python") == "password = make_password2"
    assert masked("password = form.password2", "markdown") == "password = form.password2"


def test_text_that_almost_matches_everywhere_takes_no_longer_than_other_text() -> None:
    started = time.perf_counter()
    for piece in ("token", "a.", "://a", "password: a", "sk-", "-----BEGIN PRIVATE KEY-----", 'secret="\\'):
        scrub(piece * (200_000 // len(piece)), "yaml")
    assert time.perf_counter() - started < 5
