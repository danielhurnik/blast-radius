"""A repository is somebody else's data. Nothing in it may run, nothing outside it may be read, no secret may get out.

The traps in this file are real: each test first springs its trap with plain git, or shows in another way that the
danger exists, and then does the same through the product.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from blast_radius.errors import BlastError, Invalid, NotFound
from blast_radius.ingest import gitsource
from blast_radius.ingest.discover import discover
from blast_radius.ingest.gitsource import GitRepository, read_lines
from blast_radius.settings import Settings
from tests.repositories import LINK, git, make_repository


class Trap:
    """A program that leaves a note when somebody starts it."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir()
        self._note = folder / "it-ran"
        script = folder / "trap.py"
        script.write_text(f"open({str(self._note)!r}, 'w').close()\n", encoding="utf-8")
        python = Path(sys.executable).as_posix()
        self.command = f'"{python}" "{script.as_posix()}"'
        self.transport = f"ext::{python.replace(' ', '% ')} {script.as_posix().replace(' ', '% ')}"

    def was_sprung(self) -> bool:
        """Also sets the trap again."""
        sprung = self._note.exists()
        self._note.unlink(missing_ok=True)
        return sprung


@pytest.fixture
def trap(tmp_path: Path) -> Trap:
    return Trap(tmp_path / "trap")


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    return make_repository(tmp_path / "shop", {"till.py": "x = 1\n"}, {"till.py": "x = 2\n", "notes.md": "# Shop\n"})


def lose(repository: Path, path: str) -> None:
    """Remove a file's content from the object store, as a partial clone would leave it."""
    git(repository, "repack", "-a", "-d", "--quiet")
    pack = next((repository / ".git" / "objects" / "pack").glob("*.pack"))
    lost = git(repository, "rev-parse", f"main:{path}")
    moved = pack.rename(repository / "all.pack")
    pack.with_suffix(".idx").chmod(0o600)
    pack.with_suffix(".idx").unlink()
    git(repository, "unpack-objects", "-q", stdin=moved.read_bytes())
    loose = repository / ".git" / "objects" / lost[:2] / lost[2:]
    loose.chmod(0o600)
    loose.unlink()


def plain_git_works(repository: Path) -> bool:
    """Git as anybody would start it, with the settings of the current user."""
    done = subprocess.run([gitsource._git(), "-C", str(repository), "rev-parse", "main"], capture_output=True)
    return done.returncode == 0


# -- nothing runs ---------------------------------------------------------------------------------------------------


async def test_programs_named_in_the_repositorys_settings_never_run(shop: Path, trap: Trap) -> None:
    git(shop, "read-tree", "main")
    (shop / ".gitattributes").write_text("* filter=trap diff=trap\n", encoding="utf-8")
    for name in (
        *("core.fsmonitor", "core.pager", "core.editor", "core.sshCommand", "core.askPass", "credential.helper"),
        *("diff.external", "diff.trap.textconv", "diff.trap.command", "filter.trap.smudge", "filter.trap.clean"),
        *("gpg.program", "pager.rev-list", "pager.ls-tree", "interactive.diffFilter"),
    ):
        git(shop, "config", name, trap.command)
    for command in ("rev-parse", "ls-tree", "cat-file", "rev-list", "diff-tree"):
        git(shop, "config", f"alias.{command}", f"!{trap.command}")
    git(shop, "config", "log.showSignature", "true")
    git(shop, "status")
    assert trap.was_sprung()

    repo = await GitRepository.open(str(shop))
    head = await repo.resolve("main")
    await discover(repo, head, Settings())
    history = await repo.history(head)
    await repo.changes(history[1].sha, head)
    await read_lines(shop, head, "till.py", 1, 1)
    assert not trap.was_sprung()


async def test_the_switches_hold_for_commands_that_would_start_a_program(shop: Path, trap: Trap) -> None:
    """The commands we use today start nothing. These do, so they show that each switch works."""
    git(shop, "read-tree", "main")
    hook = shop / ".git" / "hooks" / "reference-transaction"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\n{trap.command}\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    git(shop, "config", "core.fsmonitor", trap.command)
    git(shop, "config", "credential.helper", f"!{trap.command}")
    question = b"protocol=https\nhost=example.com\nusername=robin\n\n"

    for command, stdin in ((["status"], b""), (["update-ref", "refs/heads/x", "main"], b"")):
        git(shop, *command, stdin=stdin)
        assert trap.was_sprung(), command
        await gitsource._run("-C", str(shop), *command, stdin=stdin, settings=gitsource._HIDE_OWN_SETTINGS)
        assert not trap.was_sprung(), command

    with pytest.raises(subprocess.CalledProcessError):
        git(shop, "credential", "fill", stdin=question, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="")
    assert trap.was_sprung()
    answer = await gitsource._run(
        *("-C", str(shop), "credential", "fill"), stdin=question, settings=gitsource._HIDE_OWN_SETTINGS
    )
    assert answer.code != 0
    assert "terminal prompts disabled" in answer.error
    assert not trap.was_sprung()


async def test_a_missing_file_does_not_make_git_fetch_it(shop: Path, trap: Trap) -> None:
    """``ext::`` runs any program as the other end of a connection, and a repository can allow it to itself."""
    lose(shop, "till.py")
    for name, value in (
        ("core.repositoryFormatVersion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.promisor", "true"),
        ("remote.origin.url", trap.transport),
        ("protocol.ext.allow", "always"),
    ):
        git(shop, "config", name, value)
    lost = git(shop, "rev-parse", "main:till.py")
    trap.was_sprung()
    with pytest.raises(subprocess.CalledProcessError):
        git(shop, "-c", "protocol.allow=never", "cat-file", "-p", lost)
    assert trap.was_sprung()

    repo = await GitRepository.open(str(shop))
    found = await discover(repo, await repo.resolve("main"), Settings())
    assert [file.path for file in found.files] == ["notes.md"]
    assert found.skipped == {"not_in_this_clone": 1}
    with pytest.raises(BlastError, match="missing"):
        await repo.blobs([lost])
    assert not trap.was_sprung()


def test_a_git_in_the_current_folder_is_not_the_one_we_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = Path(gitsource._git())
    planted = tmp_path / real.name
    planted.write_bytes(b"")
    planted.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(tmp_path / "missing"), str(real.parent)]))
    assert Path(shutil.which(real.name, path=".") or "").name == real.name  # the usual search would find it
    gitsource._git.cache_clear()
    try:
        assert Path(gitsource._git()) == real
    finally:
        gitsource._git.cache_clear()


# -- nothing else is read -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        r"\\server\share\shop",
        "//server/share/shop",
        r"\\?\C:\shop",
        r"\\?\UNC\server\share",
        r"\\.\pipe\shop",
        r"\??\C:\shop",
        "shop",
        "../shop",
        "C:shop",
        "~/shop",
        "",
    ],
)
async def test_only_full_local_paths_are_opened(path: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def started() -> str:
        raise AssertionError("git was started")

    monkeypatch.setattr(gitsource, "_git", started)
    with pytest.raises(Invalid):
        await GitRepository.open(path)


async def test_a_reference_that_looks_like_an_option_never_reaches_git(
    shop: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = await GitRepository.open(str(shop))

    def started() -> str:
        raise AssertionError("git was started")

    monkeypatch.setattr(gitsource, "_git", started)
    for ref in ("--all", "--output=x", "-n1"):
        with pytest.raises(Invalid, match="dash"):
            await repo.resolve(ref)


async def test_the_callers_git_variables_point_nowhere(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool that runs inside a git hook inherits ``GIT_DIR``, and would silently read that repository instead."""
    other = make_repository(tmp_path / "other", {"other.py": "x = 1\n"})
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    repo = await GitRepository.open(str(shop))
    assert repo.root == shop
    assert [entry.path for entry in await repo.tree(await repo.resolve("main"))] == ["notes.md", "till.py"]


async def test_the_users_own_git_settings_stay_out_of_it(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    assert plain_git_works(shop)
    (home / ".gitconfig").write_text("this is not a git configuration\n", encoding="utf-8")
    assert not plain_git_works(shop)

    assert (await GitRepository.open(str(shop))).name == "shop"
    answer = await gitsource._run("config", "--list", "--show-scope", settings=gitsource._HIDE_OWN_SETTINGS)
    assert {line.split("\t")[0] for line in answer.error.splitlines() + answer.output.decode().splitlines()} <= {
        "local",
        "command",
    }


async def test_a_folder_of_another_user_is_refused_in_gits_own_words(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(gitsource._ENVIRONMENT, "GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(Invalid, match=r"ownership.*git config --global --add safe\.directory \S+shop$"):
        await GitRepository.open(str(shop))


async def test_a_folder_that_the_user_declared_safe_can_be_read(
    shop: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(gitsource._ENVIRONMENT, "GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    (tmp_path / ".gitconfig").write_text(f"[safe]\n\tdirectory = {shop.as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert await read_lines(shop, "main", "till.py", 1, 1) == ["x = 2"]


async def test_a_commit_cannot_be_swapped_for_another_one(shop: Path) -> None:
    first, second = git(shop, "rev-list", "--reverse", "main").split()
    git(shop, "replace", second, first)
    assert git(shop, "ls-tree", "--name-only", second) == "till.py"
    repo = await GitRepository.open(str(shop))
    assert [entry.path for entry in await repo.tree(second)] == ["notes.md", "till.py"]


async def test_the_working_folder_is_never_read(shop: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("private\n", encoding="utf-8")
    (shop / "till.py").write_text("not committed\n", encoding="utf-8")
    assert await read_lines(shop, "main", "till.py", 1, 9) == ["x = 2"]
    for path in ("../outside.txt", outside.as_posix(), ".git/config"):
        with pytest.raises(NotFound):
            await read_lines(shop, "main", path, 1, 9)


async def test_links_are_not_followed(tmp_path: Path) -> None:
    target = "../../outside.txt"
    repository = make_repository(tmp_path / "shop", {"link.py": (LINK, target), "kept.py": "x = 1\n"})
    (tmp_path / "outside.txt").write_text("private\n", encoding="utf-8")
    repo = await GitRepository.open(str(repository))
    found = await discover(repo, await repo.resolve("main"), Settings())
    assert [file.path for file in found.files] == ["kept.py"]
    assert await read_lines(repository, "main", "link.py", 1, 9) == [target]  # where it points, not what is there


# -- no secret gets out ---------------------------------------------------------------------------------------------


async def test_files_that_hold_secrets_are_never_opened(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", {".env": "LEDGER=tulip-77\n", "till.py": "x = 1\n"})
    lose(shop, ".env")
    repo = await GitRepository.open(str(shop))
    commit = await repo.resolve("main")
    with pytest.raises(BlastError):
        await repo.read(commit, ".env")  # opening it would fail now
    found = await discover(repo, commit, Settings())
    assert [file.path for file in found.files] == ["till.py"]
    assert found.skipped == {"secret": 1}

    kept = make_repository(tmp_path / "kept", {".env": "LEDGER=tulip-77\n"})
    with pytest.raises(NotFound, match="never opened"):
        await read_lines(kept, "main", ".env", 1, 9)


async def test_secrets_are_masked_before_anybody_sees_the_text(tmp_path: Path) -> None:
    key = ["-----BEGIN PRIVATE KEY-----", "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj", "Qw=="]
    source = "\n".join(
        ["first = 1", 'PASSWORD = "tulip-77"', 'KEY = """', *key, "-----END PRIVATE KEY-----", '"""', ""]
    )
    shop = make_repository(tmp_path / "shop", {"till.py": source})
    repo = await GitRepository.open(str(shop))
    (file,) = (await discover(repo, await repo.resolve("main"), Settings())).files
    lines = await read_lines(shop, "main", "till.py", 1, 99)
    assert file.redacted == 2
    assert lines == file.text.split("\n")[:-1]
    assert lines[:2] == ["first = 1", 'PASSWORD = "[REDACTED:password]"']
    # The middle of a key looks like nothing in particular, and is asked for on its own when somebody scrolls.
    assert await read_lines(shop, "main", "till.py", 5, 6) == ["[REDACTED:private_key]", ""]
