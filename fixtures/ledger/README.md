# Larkspur Ledger, stored as snapshots

Larkspur Ledger is a fictional product with a synthetic git history; [BRIEF.md](BRIEF.md) says what it is. A repository
cannot be stored inside another one, so its commits are kept here as plain files, and `build.py` turns them into a real
repository. The commit hashes are the same on every machine.

You need Python 3.12 and git 2.32 or newer.

| Path | What it is |
|---|---|
| `history.json` | The branch, the authors and the ordered list of commits |
| `base/`, `changes/` | One overlay folder per commit: the full contents of every file it adds or changes |
| `tickets/` | One file per ticket: front matter, a `## Plain` section and a `## Developer` section |
| `cases.lock.json` | The expected head and the files each ticket's commit touched. Written by `lock`, never by hand |
| `build.py`, `test_build.py` | The script and its tests |

## Get the repository

    python build.py build ../somewhere/ledger              # the whole history, main checked out
    python build.py build ../somewhere/ledger --at c012    # only up to this commit
    python build.py build ../somewhere/ledger --bare       # no working tree

The head hash is printed. If it is not the one in `cases.lock.json`, the command fails. An earlier build in the same
folder is replaced, but not if it holds edits or commits that are not stored here; `--force` throws those away. Any other
folder that is not empty is refused.

## Add a commit

Build the full history, edit the files in the built repository without committing, and capture the result:

    python build.py capture ../somewhere/ledger --id c014 --slug payout-hold --kind ticket --ticket T05 \
        --author KEY --date 2025-03-14T10:20:00+01:00 --message-file message.txt

`KEY` is a key of `authors` in `history.json`. This writes `changes/014-payout-hold/`, adds the entry to `history.json`
and makes the commit in the built repository, so the next change can start right away. Files matched by the product's
`.gitignore` are left out. A maintenance commit has `--kind maintenance` and no `--ticket`. The `base` commits are written
into `history.json` by hand.

When the history is complete, run `python build.py lock`. Until then `build` fails if an older lock is present, because
the head has moved on. `lock --fixture-version N` sets the version number; otherwise it stays as it was.

## Check it

    python build.py check                             # rebuild, compare with the lock, look for damaged files
    python build.py test-each                         # run the product's server tests at every commit
    python build.py test-each --from c010 --to c020   # or only at some of them
    python -m unittest test_build                     # the tests of build.py itself

## Format of history.json

    {
      "branch": "main",
      "authors": {"KEY": {"name": "...", "email": "...@example.com"}},
      "commits": [
        {
          "id": "c001",
          "slug": "skeleton",
          "kind": "base",
          "ticket": null,
          "author": "KEY",
          "date": "2025-01-13T09:12:00+01:00",
          "message": "Subject\n\nBody",
          "overlay": "base/01-skeleton",
          "delete": []
        }
      ]
    }

`kind` is `base`, `ticket` or `maintenance`. Every key is required. A commit that only deletes files has no overlay folder,
but still names one.

In `cases.lock.json`, `expected_files` are the files a commit edited that already existed in its parent. Files it added or
deleted are listed separately.

All files are plain, UTF-8, with LF line endings and no byte-order mark. File modes and symbolic links are not supported.
