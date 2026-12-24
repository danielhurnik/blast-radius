"""Tests for build.py on a toy history of four commits. Run with `python -m unittest test_build` in this folder."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import build

ACCENTED_PATH = "docs/příručka plateb.md"
ACCENTED_BODY = "# Příručka plateb\n\nÚčet → výplata, žádné haléře navíc.\n"
ACCENTED_MESSAGE = "Přidat příručku plateb\n\nObjednávka → výplata."

PASSING_TEST = """import unittest

from server import fees


class FeeTest(unittest.TestCase):
    def test_fee(self):
        self.assertEqual(fees.fee(1000), 25)
"""

# The head that plain `git add` and `git commit` give for the toy history below. If build.py ever arrives at another
# value, the hashes in existing locks no longer hold either.
TOY_HEAD = "4d37be1f68711534c24bcf7cde85e65ed3e82df3"

HOSTILE_CONFIG = """[user]
\tname = Somebody Else
\temail = somebody.else@example.com
[core]
\tautocrlf = true
\teol = crlf
\tsafecrlf = false
[commit]
\tgpgsign = true
[init]
\tdefaultBranch = trunk
[i18n]
\tcommitEncoding = ISO-8859-2
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def entry(number, slug, kind, overlay, message, ticket=None, delete=()):
    return {
        "id": f"c{number:03}",
        "slug": slug,
        "kind": kind,
        "ticket": ticket,
        "author": "mira" if number % 2 else "tomas",
        "date": f"2025-03-{number:02}T09:30:00+01:00",
        "message": message,
        "overlay": overlay,
        "delete": list(delete),
    }


def write_toy(root):
    write(root / "base/01-skeleton/.gitignore", "__pycache__/\n*.db\n")
    write(root / "base/01-skeleton/README.md", "# Toy\n")
    write(root / "base/01-skeleton/server/__init__.py", "")
    write(root / "base/01-skeleton/server/fees.py", "def fee(amount):\n    return amount * 2 // 100\n")
    write(root / "base/01-skeleton/server/old_rates.py", "RATES = {}\n")

    write(root / "changes/002-fee-rate/server/fees.py", "def fee(amount):\n    return amount * 25 // 1000\n")
    write(root / "changes/002-fee-rate/server/tests/__init__.py", "")
    write(root / "changes/002-fee-rate/server/tests/test_fees.py", PASSING_TEST)

    # c003 only deletes a file, so its overlay folder does not exist.
    write(root / f"changes/004-handbook/{ACCENTED_PATH}", ACCENTED_BODY)
    write(root / "changes/004-handbook/README.md", "# Toy\n\nSee docs/.\n")

    history = {
        "branch": "main",
        "authors": {
            "mira": {"name": "Mira Žáková", "email": "mira@example.com"},
            "tomas": {"name": "Tomas Reed", "email": "tomas@example.com"},
        },
        "commits": [
            entry(1, "skeleton", "base", "base/01-skeleton", "Start the toy"),
            entry(2, "fee-rate", "ticket", "changes/002-fee-rate", "Charge the agreed fee", ticket="T01"),
            entry(3, "drop-rates", "maintenance", "changes/003-drop-rates", "Drop old rates", None, ["server/old_rates.py"]),
            entry(4, "handbook", "ticket", "changes/004-handbook", ACCENTED_MESSAGE, ticket="T02"),
        ],
    }
    write(root / "history.json", json.dumps(history, indent=2, ensure_ascii=False) + "\n")
    write_ticket(root, "T01", "fee-rate", "contract", "dev")
    write_ticket(root, "T02", "handbook", "one-file", "test")


def write_ticket(root, ticket, slug, kind_of_change, split):
    write(
        root / f"tickets/{ticket}-{slug}.md",
        f"---\nid: {ticket}\ntitle: Toy ticket\nkind_of_change: {kind_of_change}\nsplit: {split}\nreporter: Ada\n---\n\n"
        "## Plain\n\nThe fee is wrong.\n\n## Developer\n\nfee() uses the old rate.\n",
    )


class BuildTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name).resolve()
        self.root = self.temp / "fixture"
        write_toy(self.root)

    def run_main(self, *args):
        """Run a command in this process. Returns the exit code, stdout and stderr."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = build.main(["--root", str(self.root), *map(str, args)])
        return code, out.getvalue(), err.getvalue()

    def succeed(self, *args):
        code, out, err = self.run_main(*args)
        self.assertEqual(code, 0, err)
        return out.strip()

    def fail_with(self, expected, *args):
        code, _, err = self.run_main(*args)
        self.assertEqual(code, 1)
        self.assertIn(expected, err)
        return err

    def edit_history(self, change):
        path = self.root / "history.json"
        history = json.loads(path.read_bytes())
        change(history)
        write(path, json.dumps(history, ensure_ascii=False))

    def capture(self, dest, **changes):
        message = self.temp / "message.txt"
        write(message, "\ufeffZaokrouhlit → dolů\r\n\r\nDruhý odstavec.\r\n")
        options = {
            "id": "c005",
            "slug": "round-down",
            "kind": "maintenance",
            "author": "tomas",
            "date": "2025-03-05T08:00:00-03:30",
            "message-file": message,
            **changes,
        }
        return ["capture", dest, *(part for key, value in options.items() for part in (f"--{key}", value))]


class SameHashTest(BuildTestCase):
    def test_building_twice_gives_the_same_known_hash(self):
        heads = {self.succeed("build", self.temp / name) for name in ("one", "two")}
        heads.add(self.succeed("build", self.temp / "bare", "--bare"))
        self.assertEqual(heads, {TOY_HEAD})

    def test_user_configuration_has_no_influence(self):
        home = self.temp / "home"
        write(home / ".gitconfig", HOSTILE_CONFIG)
        write(home / ".config/git/ignore", "*.md\n")
        write(home / ".config/git/attributes", "* text eol=crlf\n")
        hostile = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"),
            "GIT_AUTHOR_NAME": "Somebody Else",
            "GIT_COMMITTER_DATE": "2001-01-01T00:00:00Z",
            "GIT_DIR": str(self.temp / "elsewhere"),
        }
        dest = self.temp / "repo"
        with mock.patch.dict(os.environ, hostile):
            # Make sure the configuration is really in force for an ordinary git command.
            plain = subprocess.run(["git", "config", "--global", "core.autocrlf"], capture_output=True, check=True)
            self.assertEqual(plain.stdout.strip(), b"true")

            self.assertEqual(self.succeed("build", dest), TOY_HEAD)
            self.assertEqual((dest / ACCENTED_PATH).read_bytes(), ACCENTED_BODY.encode("utf-8"))

            write(dest / "docs/extra.md", "Více\n")
            captured = self.succeed(*self.capture(dest))

            # The user's own git must see a clean working tree too.
            os.environ.pop("GIT_DIR")
            status = subprocess.run(["git", "-C", dest, "status", "--porcelain"], capture_output=True, check=True)
            self.assertEqual(status.stdout, b"")
        self.assertEqual(self.succeed("build", self.temp / "again"), captured)

    def test_path_case_is_kept(self):
        # Git for Windows would file the second path under Docs/ if it were allowed to ignore case.
        fixture = build.load_fixture(self.root)
        first, second = fixture.commits[:2]
        first.files["Docs/a.md"] = b"a\n"
        second.files["docs/b.md"] = b"b\n"
        self.assertTrue(any("upper and lower case" in problem for problem in build.history_problems(fixture)))
        git = build.create_repository(fixture, self.temp / "case", (first, second), bare=True)
        paths = git.fields("ls-tree", "-r", "-z", "--name-only", "HEAD")
        self.assertIn("Docs/a.md", paths)
        self.assertIn("docs/b.md", paths)

    def test_commits_carry_what_history_says(self):
        self.succeed("build", self.temp / "repo", "--bare")
        git = build.Git(self.temp / "repo")
        log = git.text("log", "-1", "--format=%an <%ae>|%cn|%aI|%cI|%B")
        date = "2025-03-04T09:30:00+01:00"
        self.assertEqual(log, f"Tomas Reed <tomas@example.com>|Tomas Reed|{date}|{date}|{ACCENTED_MESSAGE}")
        paths = git.fields("ls-tree", "-r", "-z", "--name-only", "HEAD")
        self.assertIn(ACCENTED_PATH, paths)
        self.assertNotIn("server/old_rates.py", paths)


class DestinationTest(BuildTestCase):
    def test_foreign_folder_is_left_alone(self):
        dest = self.temp / "mine"
        write(dest / "notes.txt", "keep me\n")
        self.fail_with("not a repository this script made", "build", dest)
        subprocess.run(["git", "init", "--quiet", str(dest)], check=True)
        self.fail_with("not a repository this script made", "build", dest)
        self.assertEqual((dest / "notes.txt").read_bytes(), b"keep me\n")

    def test_earlier_build_is_replaced_unless_it_has_work_in_it(self):
        dest = self.temp / "repo"
        self.succeed("build", dest, "--at", "c001")
        self.assertTrue((dest / "server/old_rates.py").exists())
        self.assertEqual(self.succeed("build", dest), TOY_HEAD)
        self.assertFalse((dest / "server/old_rates.py").exists())

        write(dest / "README.md", "# Half-finished\n")
        self.fail_with("--force", "build", dest)
        self.assertEqual((dest / "README.md").read_bytes(), b"# Half-finished\n")
        self.assertEqual(self.succeed("build", dest, "--force"), TOY_HEAD)
        self.assertEqual((dest / "README.md").read_bytes(), b"# Toy\n\nSee docs/.\n")

    def test_head_is_compared_with_the_lock(self):
        self.succeed("lock")
        self.succeed("build", self.temp / "repo")
        write(self.root / "changes/004-handbook/README.md", "# Other\n")
        self.fail_with(TOY_HEAD, "build", self.temp / "repo")
        self.succeed("build", self.temp / "repo", "--at", "c004")


class CaptureTest(BuildTestCase):
    def setUp(self):
        super().setUp()
        self.dest = self.temp / "repo"
        self.succeed("build", self.dest)

    def test_captured_commits_equal_a_rebuild(self):
        write(self.dest / "server/fees.py", "def fee(amount):\n    return amount // 40\n")
        write(self.dest / "docs/žluťoučký kůň.md", "Nový soubor\n")
        write(self.dest / "ledger.db", "ignored\n")
        (self.dest / "README.md").unlink()
        head = self.succeed(*self.capture(self.dest))

        stored = json.loads((self.root / "history.json").read_bytes())["commits"][-1]
        self.assertEqual(stored["overlay"], "changes/005-round-down")
        self.assertEqual(stored["delete"], ["README.md"])
        self.assertEqual(stored["message"], "Zaokrouhlit → dolů\n\nDruhý odstavec.")
        overlay = build.read_overlay(self.root / stored["overlay"])
        self.assertEqual(sorted(overlay), ["docs/žluťoučký kůň.md", "server/fees.py"])
        self.assertEqual(self.succeed("build", self.temp / "again"), head)

        # The next change starts from there, this time one that only deletes.
        (self.dest / "docs/žluťoučký kůň.md").unlink()
        options = {"id": "c006", "slug": "drop-page", "date": "2025-03-06T08:00:00+01:00"}
        head = self.succeed(*self.capture(self.dest, **options))
        self.assertFalse((self.root / "changes/006-drop-page").exists())
        self.assertEqual(self.succeed("build", self.temp / "again"), head)

    def test_refusals_store_nothing(self):
        before = (self.root / "history.json").read_bytes()
        self.fail_with("nothing has changed", *self.capture(self.dest))
        write(self.dest / "docs/new.md", "new\n")
        self.fail_with("already in history.json", *self.capture(self.dest, id="c004"))
        self.fail_with("unknown author", *self.capture(self.dest, author="nobody"))
        self.fail_with("earlier than", *self.capture(self.dest, date="2025-03-01T08:00:00+01:00"))
        self.fail_with("if, and only if", *self.capture(self.dest, kind="ticket"))
        write(self.dest / "docs/new.md", "new\r\n")
        self.fail_with("carriage return", *self.capture(self.dest))
        self.assertEqual((self.root / "history.json").read_bytes(), before)
        self.assertFalse((self.root / "changes/005-round-down").exists())

    def test_stored_files_are_put_back_when_the_hashes_differ(self):
        before = (self.root / "history.json").read_bytes()
        write(self.dest / "docs/new.md", "new\n")
        real = build.load_fixture

        def damaged(root):
            write(root / "changes/005-round-down/docs/new.md", "damaged\n")
            return real(root)

        fixture = real(self.root)
        details = {"id": "c005", "slug": "round-down", "kind": "maintenance", "ticket": None, "author": "tomas"}
        details |= {"date": "2025-03-05T08:00:00+01:00", "message": "Add a page"}
        with mock.patch.object(build, "load_fixture", damaged):
            with self.assertRaisesRegex(build.FixtureError, "a rebuild gives"):
                build.capture(fixture, self.dest, details)
        self.assertEqual((self.root / "history.json").read_bytes(), before)
        self.assertFalse((self.root / "changes/005-round-down").exists())
        self.succeed(*self.capture(self.dest))

    def test_only_the_end_of_history_can_be_extended(self):
        self.succeed("build", self.dest, "--at", "c002")
        write(self.dest / "docs/new.md", "new\n")
        self.fail_with("not at the end of the stored history", *self.capture(self.dest))


class LockTest(BuildTestCase):
    def test_lock_describes_each_ticket(self):
        self.succeed("lock")
        locked = json.loads((self.root / "cases.lock.json").read_bytes())
        self.assertEqual((locked["fixture_version"], locked["branch"], locked["head"]), (1, "main", TOY_HEAD))
        first, second = locked["cases"]
        self.assertEqual((first["ticket"], first["kind_of_change"], first["split"]), ("T01", "contract", "dev"))
        self.assertEqual(first["expected_files"], ["server/fees.py"])
        self.assertEqual(first["added_files"], ["server/tests/__init__.py", "server/tests/test_fees.py"])
        self.assertEqual(second["commit"], TOY_HEAD)
        self.assertEqual(second["expected_files"], ["README.md"])
        self.assertEqual(second["added_files"], [ACCENTED_PATH])
        self.assertEqual(second["deleted_files"], [])
        self.assertIn("ok: 4 commits", self.succeed("check"))

        self.succeed("lock", "--fixture-version", "7")
        self.succeed("lock")
        self.assertEqual(json.loads((self.root / "cases.lock.json").read_bytes())["fixture_version"], 7)

    def test_check_catches_carriage_return_and_byte_order_mark(self):
        self.succeed("lock")
        path = self.root / "changes/002-fee-rate/server/fees.py"
        write(path, "def fee(amount):\r\n    return amount * 25 // 1000\r\n")
        self.fail_with("server/fees.py has a carriage return on line 1", "check")
        write(path, "\ufeffdef fee(amount):\n    return amount * 25 // 1000\n")
        self.fail_with("server/fees.py starts with a byte-order mark", "check")

    def test_check_catches_edits_after_locking(self):
        self.succeed("lock")
        write_ticket(self.root, "T01", "fee-rate", "contract", "test")
        error = self.fail_with("T01: split is dev in the lock but test now", "check")
        self.assertIn("tickets/T01-fee-rate.md", error)

        self.succeed("lock")
        lock_path = self.root / "cases.lock.json"
        write(lock_path, lock_path.read_bytes().decode("utf-8").replace('"README.md"', '"SETUP.md"'))
        self.fail_with("T02: expected_files", "check")

    def test_check_catches_unpaired_tickets(self):
        self.succeed("lock")
        write_ticket(self.root, "T03", "later", "one-file", "dev")
        (self.root / "tickets/T02-handbook.md").unlink()
        error = self.fail_with("tickets/T03-later.md has no commit", "check")
        self.assertIn("c004: ticket T02 has no file", error)
        self.fail_with("has no commit", "lock")

    def test_check_catches_mistakes_in_history(self):
        def spoil(history):
            commits = history["commits"]
            commits[1]["author"] = "nobody"
            commits[2]["delete"] = ["../outside.txt", "/etc/hosts", "C:/hosts", "server/never_there.py"]
            commits[3]["date"] = "2025-03-01T09:30:00+01:00"
            commits[3]["overlay"] = "../elsewhere"

        self.succeed("lock")
        self.edit_history(spoil)
        error = self.fail_with("c002: unknown author 'nobody'", "check")
        for expected in (
            "c003: path '../outside.txt' contains `..`",
            "c003: path '/etc/hosts' is absolute",
            "c003: path 'C:/hosts' is absolute",
            "c003: server/never_there.py is deleted but does not exist",
            "c004: date 2025-03-01T09:30:00+01:00 is earlier",
            "c004: overlay path '../elsewhere' contains `..`",
        ):
            self.assertIn(expected, error)


class TestEachTest(BuildTestCase):
    def test_every_commit_is_tested(self):
        lines = self.succeed("test-each").splitlines()
        self.assertEqual(len(lines), 4)
        self.assertIn("skeleton: no server/tests yet", lines[0])
        for line in lines[1:]:
            self.assertIn(": ok (1 tests", line)
        self.assertEqual(len(self.succeed("test-each", "--from", "c002", "--to", "c003").splitlines()), 2)

    def test_first_failure_stops_the_run(self):
        write(self.root / "changes/002-fee-rate/server/fees.py", "def fee(amount):\n    return 0\n")
        code, out, err = self.run_main("test-each")
        self.assertEqual(code, 1)
        self.assertIn("fee-rate: FAILED", out.splitlines()[-1])
        self.assertIn("AssertionError", err)


class TerminalTest(BuildTestCase):
    def test_output_survives_a_terminal_without_accents(self):
        (self.root / f"changes/004-handbook/{ACCENTED_PATH}").write_bytes(b"a\r\n")
        env = {**os.environ, "PYTHONUTF8": "0", "PYTHONIOENCODING": "ascii"}
        command = [sys.executable, build.__file__, "--root", str(self.root), "check"]
        done = subprocess.run(command, capture_output=True, env=env)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"{ACCENTED_PATH} has a carriage return", done.stderr.decode("utf-8"))
        self.assertNotIn(b"Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
