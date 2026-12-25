"""Which files are indexed, what they are taken for, and that everything left out is counted."""

from __future__ import annotations

from pathlib import Path

import pytest

from blast_radius.ingest.discover import discover
from blast_radius.ingest.filenames import CODE, holds_secrets, is_test, language, left_out
from blast_radius.ingest.gitsource import GitRepository
from blast_radius.settings import Settings
from tests.repositories import LINK, SUBMODULE, Content, make_repository

# -- what a name says -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("shop/till.py", "python"),
        ("shop/till.pyi", "python"),
        ("web/app.js", "javascript"),
        ("web/App.jsx", "javascript"),
        ("web/setup.mjs", "javascript"),
        ("web/api.ts", "typescript"),
        ("web/api.d.ts", "typescript"),
        ("web/config.mts", "typescript"),
        ("web/App.tsx", "tsx"),
        ("README.md", "markdown"),
        (".github/workflows/ci.yml", "yaml"),
        ("db/001_init.SQL", "sql"),
        ("deploy/Dockerfile", "dockerfile"),
        ("deploy/Dockerfile.worker", "dockerfile"),
        ("Makefile", "makefile"),
        (".gitignore", "text"),
        ("LICENSE", "text"),
        ("bin/py", "text"),
    ],
)
def test_the_language_comes_from_the_name(path: str, expected: str) -> None:
    assert language(path) == expected


def test_only_languages_with_a_parser_count_as_code() -> None:
    assert {language(path) for path in ("a.py", "a.js", "a.ts", "a.tsx")} == CODE
    assert not {language(path) for path in ("a.md", "a.json", "a.yml", "a.toml", "a.sql", "a.css", "a.html")} & CODE


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.production",
        "deploy/.envs/live/database",
        "certs/server.pem",
        "certs/SERVER.KEY",
        "a.p12",
        "a.pfx",
        "home/id_rsa",
        "home/id_ed25519.pub",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "infra/live.tfstate",
        "infra/live.tfvars",
        "vault.kdbx",
        "config/secrets.yaml",
        "config/Secrets.json",
        "credentials",
        "aws/credentials.csv",
    ],
)
def test_files_named_like_secrets_are_not_for_reading(path: str) -> None:
    assert holds_secrets(path)
    assert left_out(path) == "secret"


@pytest.mark.parametrize(
    "path", ["src/environment.py", "web/CredentialsForm.tsx", "docs/secrets-policy.md", "web/keys.ts"]
)
def test_files_about_secrets_are_ordinary_files(path: str) -> None:
    assert left_out(path) is None


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("web/node_modules/react/index.js", "vendored"),
        ("vendor/lib.py", "vendored"),
        ("web/dist/app.js", "generated"),
        ("api/shop_pb2.py", "generated"),
        ("web/app.js.map", "generated"),
        ("uv.lock", "lock_file"),
        ("package-lock.json", "lock_file"),
        ("pnpm-lock.yaml", "lock_file"),
        ("web/jquery.min.js", "minified"),
        ("web/logo.PNG", "binary"),
        ("web/build/setup.ts", None),
        ("server/lib/till.py", None),
        ("web/logo.svg", None),
    ],
)
def test_other_peoples_code_and_the_output_of_programs_are_left_out(path: str, reason: str | None) -> None:
    assert left_out(path) == reason


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/data/orders.json", True),
        ("server/tests/helpers.py", True),
        ("web/src/__tests__/till.ts", True),
        ("shop/test_till.py", True),
        ("shop/till_test.py", True),
        ("shop/conftest.py", True),
        ("web/src/till.test.ts", True),
        ("web/src/Till.spec.tsx", True),
        ("shop/testing.py", False),
        ("shop/contest.py", False),
        ("shop/latest_orders.py", False),
        ("web/src/test-utils.ts", False),
        ("web/src/testing/index.ts", False),
        ("docs/test_plan.md", False),
    ],
)
def test_tests_are_known_by_the_usual_conventions(path: str, expected: bool) -> None:
    assert is_test(path) is expected


# -- a whole commit -------------------------------------------------------------------------------------------------


async def look(tmp_path: Path, files: dict[str, Content], **limits: int) -> tuple[list[str], dict[str, int]]:
    repo = await GitRepository.open(str(make_repository(tmp_path / "shop", files)))
    settings = Settings().model_copy(update=limits)
    found = await discover(repo, await repo.resolve("main"), settings)
    assert len(found.files) + sum(found.skipped.values()) == len(files)
    return [file.path for file in found.files], found.skipped


async def test_a_file_arrives_as_text_with_its_facts(tmp_path: Path) -> None:
    source = b"\xef\xbb\xbf# caf\xc3\xa9\r\nPASSWORD = 'tulip-77'\r\n"
    repo = await GitRepository.open(str(make_repository(tmp_path / "shop", {"tests/till.py": source, "notes.txt": ""})))
    commit = await repo.resolve("main")
    notes, till = (await discover(repo, commit, Settings())).files
    assert (notes.path, notes.language, notes.is_test, notes.text) == ("notes.txt", "text", False, "")
    assert (till.path, till.language, till.is_test) == ("tests/till.py", "python", True)
    assert (till.text, till.redacted) == ("# café\nPASSWORD = '[REDACTED:password]'\n", 1)
    assert till.blob == {entry.path: entry.blob for entry in await repo.tree(commit)}["tests/till.py"]


async def test_everything_left_out_is_counted_by_reason(tmp_path: Path) -> None:
    files: dict[str, Content] = {
        "kept.py": "x = 1\n",
        "kept.md": "# Shop\n",
        ".env": "TOKEN=abc\n",
        "link.py": (LINK, "kept.py"),
        "module": (SUBMODULE, "1234567890123456789012345678901234567890"),
        "data.bin": b"GIF89a\0\1\2",
        "uv.lock": "version = 1\n",
        "vendor/lib.py": "x = 1\n",
        "dist/app.js": "x\n",
        "bundle.js": "x = 1;" * 1000,
        "wide.js": ("x = 1;" * 60 + "\n") * 20,
        "big.txt": "a line\n" * 200_000,
        "odd\x01name.py": "x = 1\n",
        "deep/" * 250 + "end.py": "x = 1\n",
    }
    paths, skipped = await look(tmp_path, files)
    assert paths == ["kept.md", "kept.py"]
    assert skipped == {
        "binary": 1,
        "generated": 1,
        "link": 1,
        "lock_file": 1,
        "minified": 2,
        "secret": 1,
        "submodule": 1,
        "too_large": 1,
        "unreadable_name": 2,
        "vendored": 1,
    }


async def test_a_wide_table_is_minified_only_when_it_is_code(tmp_path: Path) -> None:
    wide = ("x = 1;" * 60 + "\n") * 20
    paths, skipped = await look(tmp_path, {"wide.js": wide, "wide.csv": wide, "one.js": "x = 1;" * 60 + "\n"})
    assert (paths, skipped) == (["one.js", "wide.csv"], {"minified": 1})


async def test_over_the_limits_code_is_kept_before_other_files(tmp_path: Path) -> None:
    files: dict[str, Content] = {"a.md": "12345\n", "b.json": "12345\n", "c.py": "12345\n", "d.ts": "12345\n"}
    assert await look(tmp_path / "count", files, max_files=3) == (["a.md", "c.py", "d.ts"], {"over_limit": 1})
    assert await look(tmp_path / "bytes", files, max_total_bytes=12) == (["c.py", "d.ts"], {"over_limit": 2})


async def test_the_same_content_under_two_names_is_two_files(tmp_path: Path) -> None:
    paths, _ = await look(tmp_path, {"a.py": "x = 1\n", "b.py": "x = 1\n"})
    assert paths == ["a.py", "b.py"]
