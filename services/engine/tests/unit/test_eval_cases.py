"""Which commits become eval cases, and what is taken out of their messages."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from blast_radius.evals.commits import ticket_of, why_not
from blast_radius.evals.datasets import lines_in_patch
from blast_radius.evals.run import names_the_answer
from blast_radius.ingest.gitsource import Change, Commit

EDIT = [Change("M", "src/router.ts")]


def commit(subject: str, body: str = "", parents: int = 1) -> Commit:
    return Commit("c" * 40, ("p" * 40,) * parents, datetime(2026, 1, 1, tzinfo=UTC), subject, body)


GOOD = "fix(router): keep the trailing slash when a nested route has optional parameters"


def test_an_ordinary_commit_becomes_a_case() -> None:
    assert why_not(commit(GOOD), EDIT) is None


@pytest.mark.parametrize(
    ("subject", "reason"),
    [
        ('Revert "fix: keep the trailing slash of nested routes in every router"', "a revert"),
        ('revert: "fix(proxy): keep the body readable after a garbage collection" (#5811)', "a revert"),
        ("5.0.5", "a release or version bump"),
        ("v4.6.3-rc.1", "a release or version bump"),
        ("chore(adapters): release @hono/deno@1.0.6", "a release or version bump"),
        ("chore: prepare the 4.5.0 release with a new router and faster matching", "a release or version bump"),
        ("Bump jinja2 from 3.0 to 3.1 in the requirements of the documentation", "a release or version bump"),
        ("fix: typo", "fewer than 5 words that say something"),
        ("fix: change src/router.ts, lib/a.ts, b.ts, c.py and d.sql", "fewer than 5 words that say something"),
    ],
)
def test_commits_that_do_not_become_cases(subject: str, reason: str) -> None:
    assert why_not(commit(subject), EDIT) == reason


def test_a_revert_is_recognised_by_its_body_as_well() -> None:
    assert why_not(commit(GOOD, f"It was slow.\n\nThis reverts commit {'a1' * 20}."), EDIT) == "a revert"
    assert why_not(commit(GOOD, "Nobody reverts commit messages."), EDIT) is None


@pytest.mark.parametrize(
    "subject",
    [
        "fix: release the lock when the worker pool stops before every job has ended",
        "feat: send the version of the browser with every request to the statistics server",
    ],
)
def test_the_words_release_and_version_alone_do_not_exclude_a_commit(subject: str) -> None:
    assert why_not(commit(subject), EDIT) is None


def test_the_diff_decides_too() -> None:
    assert why_not(commit(GOOD, parents=2), EDIT) == "not exactly one parent"
    assert why_not(commit(GOOD, parents=0), EDIT) == "not exactly one parent"
    only_new_or_deleted = [Change("A", "src/new.ts"), Change("D", "src/old.ts"), Change("M", "README.md")]
    assert why_not(commit(GOOD), only_new_or_deleted) == "no existing code file edited"
    assert why_not(commit(GOOD), [Change("M", f"src/{n}.ts") for n in range(20)]) is None
    assert why_not(commit(GOOD), [Change("M", f"src/{n}.ts") for n in range(21)]) == "more than 20 files edited"


def test_a_ticket_keeps_the_words_and_loses_what_names_a_file() -> None:
    message = commit(
        "fix(body-limit): count chunks in `src/middleware/body-limit/index.ts` too (#1234)",
        "The limit was only checked with a Content-Length header, see https://example.com/a?b=c and honojs/hono#99.\n"
        "Now hono.middleware.body-limit and helper.test.ts read the stream.\n"
        "\n"
        "Co-authored-by: Somebody <somebody@example.com>",
    )
    assert ticket_of(message) == (
        "fix: count chunks in too\n"
        "The limit was only checked with a Content-Length header, see and .\n"
        "Now and read the stream."
    )


@pytest.mark.parametrize(
    "word",
    [
        "app.ts:42",
        "app.ts's",
        "`app.ts`'s",
        "\u201capp.ts\u201d",
        "app.ts\u2019s",
        "|app.ts|2|",
        "app.ts\u2026",
        "hono.app.get(options)",
    ],
)
def test_a_name_goes_together_with_what_is_attached_to_it(word: str) -> None:
    assert ticket_of(commit(f"Rework {word} for speed")) == "Rework for speed"


def test_the_subjects_of_squashed_commits_lose_their_scope() -> None:
    squashed = commit(
        "fix(app): keep the slash", "* fix(app): keep it\n* test (app): add a case\nrefactor(app)!: rename"
    )
    assert ticket_of(squashed) == "fix: keep the slash\n* fix: keep it\n* test: add a case\nrefactor!: rename"


def test_a_dotted_path_of_modules_goes_but_the_end_of_a_sentence_stays() -> None:
    assert ticket_of(commit("Use flask.json.provider for encoding. Then stop.")) == "Use for encoding. Then stop."


@pytest.mark.parametrize(
    ("ticket", "named"),
    [
        ("Rounding in money is wrong", True),
        ("Call RoundMinor for every fee", True),
        ("The payout-form has no label", True),
        ("The payout form has no label", False),
        ("Monetary amounts are wrong", False),
        ("Set it to a or b", False),
    ],
)
def test_whether_a_ticket_names_the_answer(ticket: str, named: bool) -> None:
    files = ["server/money.py", "console/payout-form.tsx", "server/__init__.py", ".gitignore"]
    assert names_the_answer(ticket, files, {"roundminor", "a", "b"}) is named


def test_a_patch_counts_only_files_that_are_edited_in_place() -> None:
    patch = """diff --git a/src/flask/app.py b/src/flask/app.py
--- a/src/flask/app.py
+++ b/src/flask/app.py
@@ -1,3 +1,3 @@
 import os
-old = 1
+new = 1
+more = 2
diff --git a/src/new.py b/src/new.py
new file mode 100644
--- /dev/null
+++ b/src/new.py
@@ -0,0 +1 @@
+x = 1
diff --git a/src/gone.py b/src/gone.py
deleted file mode 100644
--- a/src/gone.py
+++ /dev/null
@@ -1 +0,0 @@
-x = 1
diff --git a/a.py b/b.py
similarity index 90%
rename from a.py
rename to b.py
--- a/a.py
+++ b/b.py
@@ -1 +1 @@
-x = 1
+x = 2
"""
    assert lines_in_patch(patch) == {"src/flask/app.py": 3}
