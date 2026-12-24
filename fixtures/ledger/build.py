"""Turn the stored snapshots of Larkspur Ledger into a git repository.

The product's history is not kept as a nested repository. It is kept as plain files next to this script:

    history.json          branch, authors and the ordered list of commits
    base/, changes/       one overlay folder per commit: the full contents of every file it adds or changes
    tickets/T01-*.md      the ticket behind each commit of kind "ticket"
    cases.lock.json       written by `lock`: the head hash and, per ticket, the files its commit touched

`build` replays those files into a new repository. A commit hash covers the file bytes, the paths, the message, the
author, the dates and the parent, and nothing else, so the same stored files give the same hashes on every machine as
long as git is kept from adding anything of its own. Three things take care of that:

  * git reads neither the system nor the user configuration, and no GIT_* variable from the caller (see `Git`);
  * commits are fed to `git fast-import` as bytes, so no line-ending conversion or file mode comes into it;
  * paths, messages, authors and dates are checked before git sees them (see `history_problems`).

Commands: build, capture, lock, check, test-each. Run `python build.py COMMAND --help`, or see README.md.
Needs Python 3.12 and git 2.32 or newer, nothing else.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

HERE = Path(__file__).resolve().parent
HISTORY_NAME = "history.json"
LOCK_NAME = "cases.lock.json"

# Left inside the .git folder of every repository made here. `build` only ever replaces a folder that has it.
MARKER_NAME = "ledger-fixture.json"

KINDS = ("base", "ticket", "maintenance")
COMMIT_KEYS = ("id", "slug", "kind", "ticket", "author", "date", "message", "overlay", "delete")
TICKET_KEYS = ("id", "title", "kind_of_change", "split", "reporter")
TICKET_SECTIONS = ("## Plain", "## Developer")

BYTE_ORDER_MARK = b"\xef\xbb\xbf"
TEST_COMMAND = ("-m", "unittest", "discover", "-s", "server/tests", "-t", ".")
TEST_TIMEOUT_SECONDS = 300


class FixtureError(Exception):
    """Something is wrong with the stored files, the destination or git. The message is meant for the terminal."""


# --- git ------------------------------------------------------------------------------------------------------------

GIT_SETTINGS = (
    "core.autocrlf=false",
    "core.eol=lf",
    "core.quotepath=false",
    "commit.gpgsign=false",
    f"core.hooksPath={os.devnull}",
    "init.defaultBranch=main",
    # Git still reads ~/.config/git/ignore and ~/.config/git/attributes when the global configuration is switched off.
    f"core.excludesFile={os.devnull}",
    f"core.attributesFile={os.devnull}",
    # Git for Windows and macOS turn this on in new repositories, and fast-import then files docs/b.md under an
    # existing Docs/ folder. That would give another hash than on Linux.
    "core.ignoreCase=false",
)

# For .git/info/attributes, which outranks every .gitattributes file: check files out byte for byte. It also keeps
# `git status` clean for a user whose own configuration converts line endings.
CHECKOUT_ATTRIBUTES = b"* -text -ident -filter -working-tree-encoding\n"


def git_environment() -> dict[str, str]:
    """The caller's environment without any GIT_* variable, plus the few that shut out outside configuration."""
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_ATTR_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        # Only the reflog uses this identity. The commits carry the authors from history.json.
        GIT_COMMITTER_NAME="Ledger fixture",
        GIT_COMMITTER_EMAIL="fixture@example.com",
    )
    return env


def run_git(*args: str, data: bytes | None = None) -> bytes:
    command = ["git"]
    for setting in GIT_SETTINGS:
        command += ["-c", setting]
    # Without data, stdin must not be the terminal's: git should fail rather than wait for input.
    stdin = {"input": data} if data is not None else {"stdin": subprocess.DEVNULL}
    try:
        done = subprocess.run([*command, *args], capture_output=True, env=git_environment(), **stdin)
    except FileNotFoundError:
        raise FixtureError("git was not found on PATH") from None
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()
        raise FixtureError(f"git {' '.join(args)} failed with exit code {done.returncode}\n{detail}")
    return done.stdout


class Git:
    """One repository, always addressed by its own path.

    Git is never left to look for a repository in the parent folders: the destination may sit inside another one.
    """

    def __init__(self, git_dir: Path, work_tree: Path | None = None) -> None:
        self.git_dir = git_dir
        self.work_tree = work_tree

    def run(self, *args: str, data: bytes | None = None) -> bytes:
        where = [f"--git-dir={self.git_dir}"]
        if self.work_tree is not None:
            # -C as well, because `ls-files` and `clean` work relative to the current folder.
            where = ["-C", str(self.work_tree), *where, f"--work-tree={self.work_tree}"]
        return run_git(*where, *args, data=data)

    def text(self, *args: str) -> str:
        return self.run(*args).decode("utf-8").strip()

    def fields(self, *args: str) -> list[str]:
        """Run a command that was given -z and split its output."""
        return [field.decode("utf-8") for field in self.run(*args).split(b"\0") if field]

    def commits(self, branch: str) -> list[str]:
        return self.text("rev-list", "--reverse", f"refs/heads/{branch}").split()

    def changes(self, parent: str, commit: str) -> dict[str, list[str]]:
        """Paths changed between two commits by status letter: A added, M modified, D deleted."""
        fields = self.fields("diff-tree", "-r", "-z", "--no-renames", "--name-status", parent, commit)
        changed: dict[str, list[str]] = {"A": [], "M": [], "D": []}
        for status, path in zip(fields[::2], fields[1::2], strict=True):
            changed[status].append(path)
        return {status: sorted(paths) for status, paths in changed.items()}


# --- stored form ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Commit:
    id: str
    slug: str
    kind: str
    ticket: str | None
    author: str
    date: str
    message: str
    overlay: str
    delete: tuple[str, ...]
    files: dict[str, bytes]  # contents of the overlay folder, by repository path


@dataclass(frozen=True)
class Fixture:
    root: Path
    history: dict[str, Any]  # history.json as read, so that `capture` can write it back with one entry more
    commits: tuple[Commit, ...]

    @property
    def branch(self) -> str:
        return self.history["branch"]

    @property
    def authors(self) -> dict[str, dict[str, str]]:
        return self.history["authors"]

    def position(self, commit_id: str) -> int:
        for index, commit in enumerate(self.commits):
            if commit.id == commit_id:
                return index
        raise FixtureError(f"{HISTORY_NAME} has no commit {commit_id}")


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise FixtureError(f"{path} does not exist") from None
    except ValueError as error:
        raise FixtureError(f"{path} is not valid UTF-8 JSON: {error}") from None


def write_json(path: Path, data: Any) -> None:
    """Write through a temporary file, so an interrupted run cannot leave half a file behind."""
    partial = path.with_name(path.name + ".partial")
    partial.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    os.replace(partial, path)


def load_fixture(root: Path) -> Fixture:
    """Read history.json and every overlay. Only the shape is checked here; see `history_problems` for the rest."""
    history = read_json(root / HISTORY_NAME)
    if not isinstance(history, dict):
        raise FixtureError(f"{HISTORY_NAME} must hold an object")
    for key, kind in (("branch", str), ("authors", dict), ("commits", list)):
        if not isinstance(history.get(key), kind):
            raise FixtureError(f"{HISTORY_NAME} needs `{key}` ({kind.__name__})")
    for key, author in history["authors"].items():
        if not isinstance(author, dict) or not all(isinstance(author.get(part), str) for part in ("name", "email")):
            raise FixtureError(f"{HISTORY_NAME}: author {key} needs a name and an email")
    return Fixture(root, history, tuple(load_commit(root, entry) for entry in history["commits"]))


def load_commit(root: Path, entry: Any) -> Commit:
    if not isinstance(entry, dict) or set(entry) != set(COMMIT_KEYS):
        raise FixtureError(f"{HISTORY_NAME}: each commit needs exactly {', '.join(COMMIT_KEYS)}; found {entry!r:.200}")
    for key in COMMIT_KEYS:
        value = entry[key]
        if key == "delete":
            valid = isinstance(value, list) and all(isinstance(path, str) for path in value)
        else:
            valid = isinstance(value, str) or (key == "ticket" and value is None)
        if not valid:
            raise FixtureError(f"{HISTORY_NAME}: commit {entry['id']} has a wrong type for `{key}`")
    # An overlay path that leads elsewhere is reported by history_problems. Do not follow it here.
    files = {} if path_problem(entry["overlay"]) else read_overlay(root / entry["overlay"])
    return Commit(**{**entry, "delete": tuple(entry["delete"])}, files=files)


def read_overlay(folder: Path) -> dict[str, bytes]:
    """Every file below a folder by its relative path. A folder that does not exist counts as empty."""
    files: dict[str, bytes] = {}
    for parent, _, names in os.walk(folder):
        for name in names:
            path = Path(parent, name)
            if path.is_symlink():
                raise FixtureError(f"{path} is a symbolic link; only plain files are supported")
            files[repository_path(path.relative_to(folder).as_posix())] = path.read_bytes()
    return files


def repository_path(path: str) -> str:
    """Some file systems hand accented names back in decomposed form; the repository uses the composed one."""
    return unicodedata.normalize("NFC", path)


# --- checks on the stored form --------------------------------------------------------------------------------------


def path_problem(path: str) -> str | None:
    """Why a path cannot be used in the repository on every system, or None if it can."""
    if path.startswith("/") or re.match(r"[A-Za-z]:", path):
        return "is absolute"
    parts = path.split("/")
    if ".." in parts:
        return "contains `..`"
    if "" in parts or "." in parts:
        return "has an empty or `.` segment"
    if re.search(r'[\x00-\x1f\x7f<>:"\\|?*]', path):
        return "has a character that not every system can store"
    if any(part.casefold() == ".git" for part in parts):
        return "points into a .git folder"
    if path != repository_path(path):
        return "is not in composed Unicode form (NFC)"
    return None


def content_problem(data: bytes) -> str | None:
    if data.startswith(BYTE_ORDER_MARK):
        return "starts with a byte-order mark"
    if b"\r" in data:
        return f"has a carriage return on line {data[: data.index(b'\r')].count(b'\n') + 1}"
    return None


def parse_date(text: str) -> datetime:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise FixtureError(f"date {text!r} is not ISO 8601") from None
    if moment.utcoffset() is None:
        raise FixtureError(f"date {text!r} has no UTC offset")
    return moment


def history_problems(fixture: Fixture) -> list[str]:
    """Everything in history.json and the overlays that would break the build or make it differ between machines.

    The commits are replayed on a plain dictionary to notice deletions of files that do not exist (fast-import
    ignores those silently) and commits that change nothing.
    """
    problems: list[str] = []
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", fixture.branch):
        problems.append(f"branch name {fixture.branch!r} is not a plain name")
    for key, author in fixture.authors.items():
        if any(not value.strip() or re.search(r"[<>\x00-\x1f]", value) for value in (author["name"], author["email"])):
            problems.append(f"author {key} has an empty or unusable name or email")
    if not fixture.commits:
        problems.append(f"{HISTORY_NAME} has no commits")

    seen: dict[str, set[str]] = {"id": set(), "ticket": set(), "overlay": set()}
    previous_date: datetime | None = None
    tree: dict[str, bytes] = {}

    for commit in fixture.commits:

        def report(text: str) -> None:
            problems.append(f"{commit.id}: {text}")

        for name, used in seen.items():
            value = getattr(commit, name)
            if value is not None and value in used:
                report(f"{name} {value} is already used by an earlier commit")
            used.add(value)

        if not re.fullmatch(r"c\d{3,}", commit.id):
            report("the id does not look like c001")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", commit.slug):
            report(f"slug {commit.slug!r} is not lower-case words joined by hyphens")
        if commit.kind not in KINDS:
            report(f"unknown kind {commit.kind!r}")
        if (commit.kind == "ticket") != (commit.ticket is not None):
            report("a commit has a ticket if, and only if, its kind is `ticket`")
        if commit.author not in fixture.authors:
            report(f"unknown author {commit.author!r}")
        if not commit.message.strip() or re.search(r"[\r\x00]", commit.message):
            report("the message is empty or has a carriage return or null character")

        try:
            date = parse_date(commit.date)
        except FixtureError as error:
            report(str(error))
        else:
            if previous_date is not None and date < previous_date:
                report(f"date {commit.date} is earlier than the commit before it")
            previous_date = date

        if reason := path_problem(commit.overlay):
            report(f"overlay path {commit.overlay!r} {reason}")
        # Git does not store empty folders, so a commit that only deletes files has no overlay folder at all.
        elif not commit.files and not commit.delete:
            report(f"overlay {commit.overlay} is missing or empty and nothing is deleted")

        for path in sorted({*commit.files, *commit.delete}):
            if reason := path_problem(path):
                report(f"path {path!r} {reason}")
        for path, data in commit.files.items():
            if reason := content_problem(data):
                report(f"{commit.overlay}/{path} {reason}")

        before = dict(tree)
        for path in commit.delete:
            if path in commit.files:
                report(f"{path} is both deleted and present in the overlay")
            elif tree.pop(path, None) is None:
                report(f"{path} is deleted but does not exist at that point")
        tree.update(commit.files)
        if tree == before and (commit.files or commit.delete):
            report("the commit changes nothing")
        for one, other in case_collisions(tree):
            report(f"{one} and {other} differ only in upper and lower case")
    return problems


def case_collisions(tree: dict[str, bytes]) -> list[tuple[str, str]]:
    """Files or folders that a file system which ignores case (Windows, macOS) cannot keep apart."""
    names = {str(name) for path in tree for name in (PurePosixPath(path), *PurePosixPath(path).parents)}
    spelling: dict[str, str] = {}
    collisions = []
    for name in sorted(names):
        first = spelling.setdefault(name.casefold(), name)
        if first != name:
            collisions.append((first, name))
    return collisions


def stop_on(problems: list[str]) -> None:
    if problems:
        raise FixtureError("\n".join(problems))


# --- tickets --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Ticket:
    path: str  # relative to the fixture folder
    data: bytes
    fields: dict[str, str]


def load_tickets(root: Path) -> tuple[dict[str, Ticket], list[str]]:
    """Read tickets/T*.md. Returns the tickets by id and a list of what is wrong with them."""
    tickets: dict[str, Ticket] = {}
    problems: list[str] = []
    for file in sorted((root / "tickets").glob("T*.md")):
        path = f"tickets/{file.name}"
        data = file.read_bytes()
        if reason := content_problem(data):
            problems.append(f"{path} {reason}")
            continue
        text = data.decode("utf-8", "replace")
        # Front matter is `key: value` lines between two `---` lines. It is not parsed as YAML.
        front = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
        if front is None:
            problems.append(f"{path} has no front matter")
            continue
        fields = {}
        for line in front[1].splitlines():
            key, _, value = line.partition(":")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            fields[key.strip()] = value
        if missing := [key for key in TICKET_KEYS if not fields.get(key)]:
            problems.append(f"{path} has no {', '.join(missing)} in its front matter")
            continue
        body = text[front.end() :].splitlines()
        problems += [f"{path} has no `{section}` section" for section in TICKET_SECTIONS if section not in body]
        ticket_id = fields["id"]
        if not file.name.startswith(f"{ticket_id}-"):
            problems.append(f"{path} has id {ticket_id}, which does not match its file name")
        if ticket_id in tickets:
            problems.append(f"{path} repeats the id of {tickets[ticket_id].path}")
        tickets[ticket_id] = Ticket(path, data, fields)
    return tickets, problems


def pairing_problems(fixture: Fixture, tickets: dict[str, Ticket]) -> list[str]:
    """Tickets without a commit, commits without a ticket file."""
    used = {commit.ticket: commit.id for commit in fixture.commits if commit.ticket is not None}
    problems = [f"{used[ticket]}: ticket {ticket} has no file in tickets/" for ticket in used if ticket not in tickets]
    problems += [f"{ticket.path} has no commit" for key, ticket in tickets.items() if key not in used]
    if fixture.commits and fixture.commits[0].ticket is not None:
        problems.append("the first commit cannot belong to a ticket: it has no parent to compare with")
    return problems


# --- building -------------------------------------------------------------------------------------------------------


def fast_import_stream(fixture: Fixture, commits: tuple[Commit, ...], ref: str, parent: str | None = None) -> bytes:
    """The input for `git fast-import`: the given commits in order on `ref`, starting from `parent` if there is one."""
    parts: list[bytes] = [b"feature done\n"]

    def add_data(data: bytes) -> None:
        parts.extend((b"data %d\n" % len(data), data, b"\n"))

    for number, commit in enumerate(commits):
        author = fixture.authors[commit.author]
        person = f"{author['name']} <{author['email']}> {git_date(commit.date)}"
        parts.append(f"commit {ref}\nauthor {person}\ncommitter {person}\n".encode("utf-8"))
        add_data((commit.message.strip("\n") + "\n").encode("utf-8"))
        if number == 0 and parent is not None:
            parts.append(f"from {parent}\n".encode("ascii"))
        for path in sorted(commit.delete):
            parts.append(f"D {path}\n".encode("utf-8"))
        for path in sorted(commit.files):
            parts.append(f"M 100644 inline {path}\n".encode("utf-8"))
            add_data(commit.files[path])
    parts.append(b"done\n")
    return b"".join(parts)


def git_date(text: str) -> str:
    """An ISO 8601 date in git's raw form: seconds since 1970 and the offset."""
    moment = parse_date(text)
    minutes = int(moment.utcoffset().total_seconds()) // 60
    hours, rest = divmod(abs(minutes), 60)
    return f"{int(moment.timestamp())} {'-' if minutes < 0 else '+'}{hours:02}{rest:02}"


def create_repository(fixture: Fixture, dest: Path, commits: tuple[Commit, ...], bare: bool) -> Git:
    """Create a repository in `dest`, which must be missing or empty, and import the commits into it."""
    # An empty --template keeps out the sample hooks and whatever template folder the user has configured.
    options = ["--quiet", "--template=", "--object-format=sha1", f"--initial-branch={fixture.branch}"]
    run_git("init", *options, *(["--bare"] if bare else []), str(dest))
    git = Git(dest) if bare else Git(dest / ".git", dest)
    write_marker(git, None)
    (git.git_dir / "info").mkdir(exist_ok=True)
    (git.git_dir / "info" / "attributes").write_bytes(CHECKOUT_ATTRIBUTES)
    git.run("config", "core.fileMode", "false")

    ref = f"refs/heads/{fixture.branch}"
    git.run("fast-import", "--quiet", "--done", data=fast_import_stream(fixture, commits, ref))
    if not bare:
        git.run("checkout", "--quiet", "--force", fixture.branch)
    write_marker(git, git.text("rev-parse", "--verify", ref))
    return git


@contextmanager
def temporary_repository(fixture: Fixture, bare: bool = True) -> Iterator[Git]:
    with tempfile.TemporaryDirectory(prefix="ledger-", ignore_cleanup_errors=True) as folder:
        # Resolved because the temporary folder can be a link (macOS) or a short 8.3 name (Windows).
        yield create_repository(fixture, Path(folder).resolve() / "repo", fixture.commits, bare)


# --- destination folders --------------------------------------------------------------------------------------------


def write_marker(git: Git, head: str | None) -> None:
    write_json(git.git_dir / MARKER_NAME, {"made_by": "fixtures/ledger/build.py", "head": head})


def open_made_here(dest: Path) -> tuple[Git, str | None] | None:
    """The repository in `dest` and the head recorded in its marker, or None if this script did not make it."""
    for git in (Git(dest / ".git", dest), Git(dest)):
        if (git.git_dir / MARKER_NAME).is_file():
            return git, read_json(git.git_dir / MARKER_NAME)["head"]
    return None


def prepare_destination(dest: Path, force: bool) -> None:
    """Make sure `dest` is missing or empty. An earlier build is removed, unless there is work in it."""
    if dest.exists() and not dest.is_dir():
        raise FixtureError(f"{dest} is a file")
    if not dest.exists() or not any(dest.iterdir()):
        return
    made_here = open_made_here(dest)
    if made_here is None:
        raise FixtureError(f"{dest} is not empty and is not a repository this script made; nothing was written")
    git, recorded = made_here
    # Without a recorded head the earlier build was interrupted, so nobody has worked there.
    if recorded is not None and not force:
        moved = git.text("rev-parse", "HEAD") != recorded
        if moved or (git.work_tree is not None and working_tree_is_dirty(git)):
            raise FixtureError(
                f"{dest} has commits or edits that are not stored here; "
                "use `capture` to keep them or `build --force` to throw them away"
            )
    # .git goes last: as long as the marker is there, an interrupted removal can simply be repeated.
    for entry in sorted(dest.iterdir(), key=lambda entry: entry.name == ".git"):
        if entry.is_dir() and not entry.is_symlink() and not entry.is_junction():
            remove_folder(entry)
        else:
            entry.unlink()


def remove_folder(folder: Path) -> None:
    def make_writable(function, path, _error) -> None:  # git's object files are read-only, which stops Windows
        os.chmod(path, stat.S_IWRITE)
        function(path)

    shutil.rmtree(folder, onexc=make_writable)


def working_tree_is_dirty(git: Git) -> bool:
    return bool(git.run("status", "--porcelain", "-z", "--untracked-files=all"))


# --- commands -------------------------------------------------------------------------------------------------------


def build(fixture: Fixture, dest: Path, at: str | None = None, bare: bool = False, force: bool = False) -> str:
    """Create the repository in `dest` and return its head."""
    stop_on(history_problems(fixture))
    commits = fixture.commits if at is None else fixture.commits[: fixture.position(at) + 1]
    prepare_destination(dest, force)
    return create_repository(fixture, dest, commits, bare).text("rev-parse", "HEAD")


def working_tree_changes(git: Git) -> tuple[dict[str, bytes], list[str]]:
    """Files that differ from HEAD (with their bytes) and tracked files that are gone.

    Git only says which files count, so that .gitignore is honoured. The comparison is on the raw bytes, against the
    object names in HEAD.
    """
    head = {}
    for line in git.fields("ls-tree", "-r", "-z", "HEAD"):
        details, _, path = line.partition("\t")
        head[path] = details.split()[2]

    present: set[str] = set()
    changed: dict[str, bytes] = {}
    for name in git.fields("ls-files", "-z", "--cached", "--others", "--exclude-standard"):
        file = git.work_tree / name
        if file.is_symlink() or name.endswith("/"):
            raise FixtureError(f"{name} is a symbolic link or a nested repository; only plain files are supported")
        if not file.is_file():
            continue
        path = repository_path(name)
        present.add(path)
        data = file.read_bytes()
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != head.get(path):
            changed[path] = data
    return changed, sorted(set(head) - present)


def capture(fixture: Fixture, dest: Path, details: dict[str, Any]) -> str:
    """Store the uncommitted work in `dest` as the next commit, commit it there, and return the new head.

    The commit is made twice: once on top of the existing history in `dest`, and once by rebuilding everything from
    the stored files. If the two hashes differ, the stored files are put back as they were.
    """
    stop_on(history_problems(fixture))
    if any(commit.id == details["id"] for commit in fixture.commits):
        raise FixtureError(f"{details['id']} is already in {HISTORY_NAME}")
    made_here = open_made_here(dest)
    if made_here is None or made_here[0].work_tree is None:
        raise FixtureError(f"{dest} is not a checked-out repository this script made")
    git = made_here[0]

    branch_ref = f"refs/heads/{fixture.branch}"
    with temporary_repository(fixture) as rebuilt:
        parent = rebuilt.text("rev-parse", "HEAD")
    if git.text("rev-parse", "--symbolic-full-name", "HEAD") != branch_ref or git.text("rev-parse", "HEAD") != parent:
        raise FixtureError(f"{dest} is not at the end of the stored history ({fixture.branch} at {parent})")

    changed, deleted = working_tree_changes(git)
    if not changed and not deleted:
        raise FixtureError(f"nothing has changed in {dest}")

    overlay = f"changes/{details['id'].removeprefix('c')}-{details['slug']}"
    entry = {**details, "overlay": overlay, "delete": deleted}
    commit = Commit(**{**entry, "delete": tuple(deleted)}, files=changed)
    history = {**fixture.history, "commits": [*fixture.history["commits"], {key: entry[key] for key in COMMIT_KEYS}]}
    stop_on(history_problems(Fixture(fixture.root, history, (*fixture.commits, commit))))

    folder = fixture.root / overlay
    if folder.exists():
        raise FixtureError(f"{folder} already exists")
    history_path = fixture.root / HISTORY_NAME
    history_before = history_path.read_bytes()
    capture_ref = f"refs/capture/{commit.id}"
    try:
        for path, data in changed.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(data)
        write_json(history_path, history)

        # --force replaces a reference that a failed attempt may have left behind.
        stream = fast_import_stream(fixture, (commit,), capture_ref, parent)
        git.run("fast-import", "--quiet", "--done", "--force", data=stream)
        head = git.text("rev-parse", "--verify", capture_ref)
        with temporary_repository(load_fixture(fixture.root)) as rebuilt:
            expected = rebuilt.text("rev-parse", "HEAD")
        if head != expected:
            raise FixtureError(f"the commit made in {dest} is {head}, but a rebuild gives {expected}")
    except BaseException:
        history_path.write_bytes(history_before)
        if folder.exists():
            remove_folder(folder)
        raise

    git.run("update-ref", branch_ref, head, parent)
    git.run("update-ref", "-d", capture_ref)
    git.run("reset", "--quiet", "--mixed")  # brings the index up to date and leaves the files alone
    write_marker(git, head)
    if working_tree_is_dirty(git):
        raise FixtureError(f"{commit.id} is stored, but {dest} still differs from it; look at `git status` there")
    return head


def describe_cases(fixture: Fixture, tickets: dict[str, Ticket], git: Git) -> dict[str, Any]:
    """Everything in the lock except its version: what the repository contains, read back from git."""
    hashes = git.commits(fixture.branch)
    cases = []
    for number, commit in enumerate(fixture.commits):
        if commit.ticket is None:
            continue
        ticket = tickets[commit.ticket]
        changes = git.changes(hashes[number - 1], hashes[number])
        cases.append(
            {
                "ticket": commit.ticket,
                "ticket_file": ticket.path,
                "kind_of_change": ticket.fields["kind_of_change"],
                "split": ticket.fields["split"],
                "commit_id": commit.id,
                "commit": hashes[number],
                "parent": hashes[number - 1],
                "expected_files": changes["M"],
                "added_files": changes["A"],
                "deleted_files": changes["D"],
            }
        )
    canonical = json.dumps(cases, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return {
        "branch": fixture.branch,
        "head": hashes[-1],
        "tickets_sha256": {ticket.path: hashlib.sha256(ticket.data).hexdigest() for ticket in tickets.values()},
        "cases_sha256": hashlib.sha256(canonical).hexdigest(),
        "cases": cases,
    }


def all_problems(fixture: Fixture) -> tuple[dict[str, Ticket], list[str]]:
    tickets, problems = load_tickets(fixture.root)
    return tickets, [*history_problems(fixture), *problems, *pairing_problems(fixture, tickets)]


def lock(fixture: Fixture, version: int | None = None) -> dict[str, Any]:
    """Write cases.lock.json. The version number stays as it is in the present lock unless a new one is given."""
    tickets, problems = all_problems(fixture)
    stop_on(problems)
    path = fixture.root / LOCK_NAME
    if version is None:
        version = read_json(path)["fixture_version"] if path.exists() else 1
    with temporary_repository(fixture) as git:
        locked = {"fixture_version": version, **describe_cases(fixture, tickets, git)}
    write_json(path, locked)
    return locked


def check(fixture: Fixture) -> list[str]:
    """Everything that is wrong with the stored files or differs from the lock. An empty list means all is well."""
    tickets, problems = all_problems(fixture)
    path = fixture.root / LOCK_NAME
    if not path.exists():
        return [*problems, f"{LOCK_NAME} does not exist; run `lock`"]
    if problems:
        return [*problems, f"not compared with {LOCK_NAME} because of the above"]
    with temporary_repository(fixture) as git:
        current = describe_cases(fixture, tickets, git)
    locked = read_json(path)
    version = locked.pop("fixture_version", None)
    if type(version) is not int or version < 1:
        problems.append(f"{LOCK_NAME}: fixture_version is not a positive integer")
    return problems + differences(locked, current, LOCK_NAME)


def differences(locked: Any, current: Any, where: str) -> list[str]:
    """Compare two JSON values and name each place where they differ."""
    if isinstance(locked, dict) and isinstance(current, dict):
        found = []
        for key in sorted({*locked, *current}):
            if key not in current:
                found.append(f"{where}: {key} is locked but no longer there")
            elif key not in locked:
                found.append(f"{where}: {key} is not in the lock")
            else:
                found += differences(locked[key], current[key], f"{where}: {key}")
        return found
    if where.endswith(": cases") and isinstance(locked, list):
        by_ticket = [{case["ticket"]: case for case in cases} for cases in (locked, current)]
        if found := differences(*by_ticket, where):
            return found
    return [] if locked == current else [f"{where} is {locked} in the lock but {current} now"]


def test_each(fixture: Fixture, first: str | None = None, last: str | None = None) -> bool:
    """Run the server tests at each commit, oldest first. Stops at the first failure and returns False."""
    stop_on(history_problems(fixture))
    start = 0 if first is None else fixture.position(first)
    end = len(fixture.commits) if last is None else fixture.position(last) + 1
    if start >= end:
        raise FixtureError(f"{first} comes after {last}")
    with temporary_repository(fixture, bare=False) as git:
        hashes = git.commits(fixture.branch)
        for commit, commit_hash in list(zip(fixture.commits, hashes, strict=True))[start:end]:
            label = f"{commit.id} {commit_hash[:10]} {commit.slug}"
            git.run("checkout", "--quiet", "--force", "--detach", commit_hash)
            git.run("clean", "-ffdxq")
            if not (git.work_tree / "server" / "tests").is_dir():
                print(f"{label}: no server/tests yet", flush=True)
                continue
            started = time.monotonic()
            passed, output = run_server_tests(git.work_tree)
            count = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
            summary = f"{count[1] if count else 'no'} tests, {time.monotonic() - started:.1f} s"
            print(f"{label}: {'ok' if passed else 'FAILED'} ({summary})", flush=True)
            if not passed:
                print(output, file=sys.stderr)
                return False
    return True


def run_server_tests(folder: Path) -> tuple[bool, str]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        done = subprocess.run(
            [sys.executable, *TEST_COMMAND],
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=TEST_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        output = (error.stdout or b"").decode("utf-8", "replace")
        return False, f"{output}\nstopped after {TEST_TIMEOUT_SECONDS} seconds"
    return done.returncode == 0, done.stdout.decode("utf-8", "replace")


# --- command line ---------------------------------------------------------------------------------------------------


def parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build and maintain the Larkspur Ledger demo repository.")
    parser.add_argument("--root", type=Path, default=HERE, help="folder with history.json (default: next to build.py)")
    commands = parser.add_subparsers(dest="command", required=True)

    sub = commands.add_parser("build", help="create the repository")
    sub.add_argument("dest", type=Path)
    sub.add_argument("--at", metavar="cNNN", help="stop after this commit; the head is then not compared with the lock")
    sub.add_argument("--bare", action="store_true", help="no working tree")
    sub.add_argument("--force", action="store_true", help="throw away uncaptured work in an earlier build")

    sub = commands.add_parser("capture", help="store the edits made in a built repository as the next commit")
    sub.add_argument("dest", type=Path)
    sub.add_argument("--id", required=True, metavar="cNNN")
    sub.add_argument("--slug", required=True)
    sub.add_argument("--kind", required=True, choices=("ticket", "maintenance"))
    sub.add_argument("--ticket", metavar="TNN")
    sub.add_argument("--author", required=True, metavar="KEY", help="a key of `authors` in history.json")
    sub.add_argument("--date", required=True, metavar="ISO", help="for example 2025-03-14T10:20:00+01:00")
    sub.add_argument("--message-file", required=True, type=Path, help="UTF-8 text file with the commit message")

    sub = commands.add_parser("lock", help="write cases.lock.json")
    sub.add_argument("--fixture-version", type=int, metavar="N", help="default: keep the present number, or 1")

    commands.add_parser("check", help="rebuild and compare with cases.lock.json")

    sub = commands.add_parser("test-each", help="run the server tests at every commit")
    sub.add_argument("--from", dest="first", metavar="cNNN", help="first commit to test")
    sub.add_argument("--to", dest="last", metavar="cNNN", help="last commit to test")
    return parser.parse_args(argv)


def read_message(path: Path) -> str:
    """The message without the byte-order mark, line endings and outer blank lines an editor may have put there."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise FixtureError(f"cannot read the message file: {error}") from None
    return text.replace("\r\n", "\n").strip()


def run_command(args: argparse.Namespace) -> int:
    fixture = load_fixture(args.root.resolve())

    if args.command == "build":
        head = build(fixture, args.dest.resolve(), args.at, args.bare, args.force)
        print(head)
        lock_path = fixture.root / LOCK_NAME
        if args.at is None and lock_path.exists():
            locked = read_json(lock_path)["head"]
            if locked != head:
                raise FixtureError(
                    f"the head is {head}, but {LOCK_NAME} has {locked}; "
                    "run `lock` if the stored files were changed on purpose"
                )

    elif args.command == "capture":
        details = {key: getattr(args, key) for key in ("id", "slug", "kind", "ticket", "author", "date")}
        details["message"] = read_message(args.message_file)
        print(capture(fixture, args.dest.resolve(), details))

    elif args.command == "lock":
        locked = lock(fixture, args.fixture_version)
        for case in locked["cases"]:
            counts = ", ".join(f"{len(case[f'{name}_files'])} {name}" for name in ("expected", "added", "deleted"))
            print(f"{case['ticket']} {case['commit_id']} {case['commit'][:10]}: {counts}")
        print(f"{LOCK_NAME}: version {locked['fixture_version']}, head {locked['head']}")

    elif args.command == "check":
        stop_on(check(fixture))
        print(f"ok: {len(fixture.commits)} commits match {LOCK_NAME}")

    elif args.command == "test-each":
        return 0 if test_each(fixture, args.first, args.last) else 1

    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # not when a caller has put a StringIO there
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return run_command(parse_arguments(argv))
    except FixtureError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
