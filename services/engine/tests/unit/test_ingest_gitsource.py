"""Reading commits: what a path or a reference means, and what comes out of the object store."""

from __future__ import annotations

import asyncio
from pathlib import Path

import psutil
import pytest

from blast_radius.errors import Invalid, NotFound, Unavailable
from blast_radius.ingest import gitsource
from blast_radius.ingest.gitsource import Change, GitRepository, decode, read_lines, split_lines
from tests.repositories import LINK, SUBMODULE, Commit, Content, git, make_repository

ELSEWHERE = "1234567890123456789012345678901234567890"


async def head_of(repo: GitRepository) -> str:
    return await repo.resolve("HEAD")


# -- opening --------------------------------------------------------------------------------------------------------


async def test_a_folder_inside_the_repository_leads_to_its_top(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", {"src/till.py": "x = 1\n"})
    (shop / "src" / "deep").mkdir(parents=True)
    for place in (shop, shop / "src" / "deep"):
        repo = await GitRepository.open(str(place))
        assert repo.root == shop
        assert repo.name == "shop"
    # Paths stay relative to the repository, wherever it was opened from.
    assert [entry.path for entry in await repo.tree(await head_of(repo))] == ["src/till.py"]


async def test_bare_repositories_and_the_git_folder_itself_are_fine(tmp_path: Path) -> None:
    bare = make_repository(tmp_path / "shop.git", {"till.py": "x = 1\n"}, bare=True)
    repo = await GitRepository.open(str(bare))
    assert (repo.root, repo.name) == (bare, "shop")
    assert await read_lines(bare, "main", "till.py", 1, 5) == ["x = 1"]

    normal = make_repository(tmp_path / "stall", {"till.py": "x = 1\n"})
    assert (await GitRepository.open(str(normal / ".git"))).name == "stall"


async def test_a_path_copied_from_the_file_manager_comes_with_quotes(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "corner shop", {"till.py": "x = 1\n"})
    assert (await GitRepository.open(f' "{shop}" ')).root == shop


async def test_a_folder_without_a_repository_is_refused_with_a_reason(tmp_path: Path) -> None:
    with pytest.raises(Invalid, match=r"cannot open .*: not a git repository"):
        await GitRepository.open(str(tmp_path))
    with pytest.raises(Invalid, match=r"cannot open .*nowhere: .*No such file"):
        await GitRepository.open(str(tmp_path / "nowhere"))


async def test_a_linked_worktree_opens_like_any_other_folder(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", {"till.py": "x = 1\n"})
    git(shop, "worktree", "add", "--quiet", str(tmp_path / "second"), "-b", "side")
    repo = await GitRepository.open(str(tmp_path / "second"))
    assert repo.root == tmp_path / "second"
    assert await repo.resolve("side") == await repo.resolve("main")


# -- references -----------------------------------------------------------------------------------------------------


async def test_branches_tags_and_short_hashes_become_full_hashes(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", {"a.py": "1\n"}, {"a.py": "2\n"})
    first, second = git(shop, "rev-list", "--reverse", "main").split()
    git(shop, "-c", "user.name=Robin", "-c", "user.email=robin@example.com", "tag", "-a", "v1", first, "-m", "one")
    repo = await GitRepository.open(str(shop))
    assert await repo.resolve("main") == second
    assert await repo.resolve("main~1") == first
    assert await repo.resolve("v1") == first  # the commit, not the tag object
    assert await repo.resolve(first[:9]) == first


@pytest.mark.parametrize("ref", ["nowhere", "", "^main", "main..main", "main:a.py", "main^{tree}", "a\0b"])
async def test_what_is_not_one_commit_is_refused(tmp_path: Path, ref: str) -> None:
    repo = await GitRepository.open(str(make_repository(tmp_path / "shop", {"a.py": "1\n"})))
    with pytest.raises(Invalid):
        await repo.resolve(ref)


async def test_a_repository_without_commits_says_so(tmp_path: Path) -> None:
    repo = await GitRepository.open(str(make_repository(tmp_path / "empty")))
    with pytest.raises(Invalid, match="no commit called 'HEAD'"):
        await repo.resolve("HEAD")


# -- files ----------------------------------------------------------------------------------------------------------


async def test_a_tree_lists_every_file_with_its_size_and_type(tmp_path: Path) -> None:
    files: dict[str, Content] = {
        "a file.txt": "four\n",
        "sub/příliš žluťoučký.py": "x = 1\n",
        "link": (LINK, "sub"),
        "other": (SUBMODULE, ELSEWHERE),
    }
    repo = await GitRepository.open(str(make_repository(tmp_path / "shop", files)))
    tree = {entry.path: entry for entry in await repo.tree(await head_of(repo))}
    assert {path: (entry.mode, entry.size) for path, entry in tree.items()} == {
        "a file.txt": ("100644", 5),
        "sub/příliš žluťoučký.py": ("100644", 6),
        "link": (LINK, 3),
        "other": (SUBMODULE, None),
    }
    assert tree["other"].blob == ELSEWHERE


async def test_contents_come_back_byte_for_byte(tmp_path: Path) -> None:
    contents = {
        "empty": b"",
        "no newline": b"last line",
        "looks like a header": b"\n1234 blob 3\nabc\n\n",
        "binary": bytes(range(256)),
        "windows": b"a\r\nb\r\n",
    }
    repo = await GitRepository.open(str(make_repository(tmp_path / "shop", contents)))
    tree = await repo.tree(await head_of(repo))
    blobs = await repo.blobs(entry.blob for entry in tree)
    assert {entry.path: blobs[entry.blob] for entry in tree} == contents
    assert await repo.blobs([]) == {}


async def test_lines_are_counted_as_the_parsers_count_them() -> None:
    assert split_lines("a\nb\n") == ["a", "b"]
    assert split_lines("a\nb") == ["a", "b"]
    assert split_lines("a\n\n") == ["a", ""]
    assert split_lines("") == []
    assert split_lines("a\x0cb\u2028c\n") == ["a\x0cb\u2028c"]
    assert decode(b"\xef\xbb\xbfa\r\nb\xff\n") == "a\nb\N{REPLACEMENT CHARACTER}\n"


async def test_a_slice_of_a_file_ends_where_the_file_ends(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", {"a.py": "one\r\ntwo\r\nthree\r\n"}, {"a.py": "new\n"})
    assert await read_lines(shop, "main~1", "a.py", 2, 2) == ["two"]
    assert await read_lines(shop, "main~1", "a.py", 2, 99) == ["two", "three"]
    assert await read_lines(shop, "main~1", "a.py", 9, 99) == []
    assert await read_lines(shop, "main", "a.py", 1, 99) == ["new"]


async def test_a_file_that_the_commit_does_not_have_is_not_found(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", {"src/a.py": "one\n"})
    for path in ("b.py", "src", "../a.py", ""):
        with pytest.raises(NotFound):
            await read_lines(shop, "main", path, 1, 1)


# -- history --------------------------------------------------------------------------------------------------------


async def test_history_lists_children_before_their_parents(tmp_path: Path) -> None:
    shop = make_repository(
        tmp_path / "shop",
        Commit({"a.py": "1\n"}, "Start the shop"),
        # Somebody's clock was slow, so this looks older than the commit it is based on.
        Commit({"b.py": "1\n"}, "Add a till\n\nIt counts.\nSlowly.\n", "1600000000 +0200", "side", "refs/heads/main"),
        Commit({"c.py": "1\n"}, "Merge the till", "1700000100 +0000", merges=["refs/heads/side"]),
    )
    repo = await GitRepository.open(str(shop))
    history = await repo.history(await head_of(repo))
    assert [commit.subject for commit in history] == ["Merge the till", "Add a till", "Start the shop"]
    merge, side, start = history
    assert merge.parents == (start.sha, side.sha)
    assert side.body == "It counts.\nSlowly."
    assert side.authored.isoformat() == "2020-09-13T12:26:40+00:00"
    assert start.parents == ()
    assert await repo.history(merge.sha, limit=2) == history[:2]


async def test_old_commits_with_an_impossible_time_zone_can_be_read(tmp_path: Path) -> None:
    shop = make_repository(tmp_path / "shop", Commit({"a.py": "1\n"}, b"Caf\xe9", "1315449530 +51800"))
    repo = await GitRepository.open(str(shop))
    (only,) = await repo.history("main")
    assert only.authored.year == 2011
    assert only.subject.startswith("Caf")


async def test_a_renamed_file_is_one_deleted_and_one_added(tmp_path: Path) -> None:
    text = "the same text\n" * 20
    shop = make_repository(
        tmp_path / "shop",
        {"old name.py": text, "kept.py": "1\n", "changed.py": "1\n", "gone.py": "1\n"},
        {"old name.py": None, "new name.py": text, "changed.py": "2\n", "gone.py": None},
    )
    repo = await GitRepository.open(str(shop))
    assert await repo.changes("main~1", "main") == [
        Change("M", "changed.py"),
        Change("D", "gone.py"),
        Change("A", "new name.py"),
        Change("D", "old name.py"),
    ]


# -- processes ------------------------------------------------------------------------------------------------------

WAIT = ("-c", "alias.wait=!sleep 20", "wait")
"""A git that starts a program and waits for it."""


async def started_by_us() -> list[psutil.Process]:
    """Git and what it started, as soon as all of it runs."""
    for _ in range(500):
        family = psutil.Process().children(recursive=True)
        if any(process.name().startswith("sleep") for process in family):
            return family
        await asyncio.sleep(0.01)
    raise AssertionError("git did not start anything")


async def test_a_git_that_takes_too_long_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gitsource, "_TIMEOUT_S", 0.5)
    async with asyncio.timeout(10):
        waiting = asyncio.ensure_future(gitsource._run(*WAIT, settings={}))
        family = await started_by_us()
        with pytest.raises(Unavailable, match="did not finish"):
            await waiting
    assert psutil.wait_procs(family, timeout=5)[1] == []


async def test_cancelling_leaves_nothing_running() -> None:
    async with asyncio.timeout(10):
        waiting = asyncio.ensure_future(gitsource._run(*WAIT, settings={}))
        family = await started_by_us()
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
    assert psutil.wait_procs(family, timeout=5)[1] == []
