"""The commands, as far as they can be tried without starting anything."""

from __future__ import annotations

import stat
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer

from blast_radius import cli
from blast_radius.errors import Unavailable
from blast_radius.paths import Paths
from blast_radius.runtime.instance import announce, only_instance


@pytest.fixture
def paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Paths:
    found = Paths(tmp_path)
    monkeypatch.setattr(cli, "project_paths", lambda: found)
    return found


@pytest.fixture
def already_running(paths: Paths) -> Iterator[Paths]:
    with only_instance(paths) as alone:
        assert alone
        announce(paths, api_port=8791, bolt_port=17691)
        yield paths


def blast(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int:
    """The exit code of ``blast <arguments>``."""
    monkeypatch.setattr(sys, "argv", ["blast", *arguments])
    with pytest.raises(SystemExit) as left:
        cli.main()
    return int(left.value.code or 0)


@pytest.mark.parametrize(
    "command", ["snapshots", "runs", "show r1", "approve r1", "bounce r1 why", "purge r1", "audit", "index ."]
)
def test_commands_that_need_a_running_blast_radius_say_how_to_start_it(
    paths: Paths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    assert blast(monkeypatch, *command.split()) == 1
    assert capsys.readouterr().err.strip() == "Blast Radius is not running. Start it with `npm start`."


@pytest.mark.parametrize("command", ["up", "demo"])
def test_a_second_start_points_to_the_first(
    already_running: Paths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    assert blast(monkeypatch, command) == 0
    assert "already running: http://127.0.0.1:8791. `npm run stop` ends it." in capsys.readouterr().out


@pytest.mark.parametrize("command", ["reset --yes", "eval ledger"])
def test_the_store_is_not_touched_while_it_is_in_use(
    already_running: Paths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    already_running.data.mkdir(parents=True)
    assert blast(monkeypatch, *command.split()) == 1
    assert "End it with `npm run stop` first" in capsys.readouterr().err
    assert already_running.data.is_dir()


def test_reset_deletes_what_was_stored_and_nothing_else(paths: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    stored = [
        paths.database,
        paths.neo4j / "instance" / "data" / "store",
        paths.neo4j_auth,
        paths.demo_repo / ".git" / "objects" / "ab",
    ]
    installed = [paths.neo4j / "dist" / "bin" / "neo4j.bat", paths.local / "venv" / "python", paths.fixture / "x.py"]
    evals = [paths.local_evals / "own.report.json", paths.datasets / "flask.git" / "HEAD"]
    for file in [*stored, *installed, *evals]:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("x", encoding="utf-8")
    (paths.demo_repo / ".git" / "objects" / "ab").chmod(stat.S_IREAD)  # the way git leaves its objects

    assert blast(monkeypatch, "reset", "--yes") == 0
    assert [file.name for file in stored if file.exists()] == []
    assert all(file.exists() for file in [*installed, *evals])


def test_reset_asks_first(paths: Paths, monkeypatch: pytest.MonkeyPatch) -> None:
    paths.data.mkdir(parents=True)
    monkeypatch.setattr("typer.confirm", lambda *_, **options: (_ for _ in ()).throw(typer.Abort()))
    assert blast(monkeypatch, "reset") == 1
    assert paths.data.is_dir()


def test_stopping_when_nothing_runs(
    paths: Paths, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert blast(monkeypatch, "stop") == 0
    assert "Nothing was running." in capsys.readouterr().out


def test_every_reason_is_told_when_several_things_fail_at_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail() -> None:
        raise ExceptionGroup(
            "tasks", [Unavailable("Neo4j stopped."), ExceptionGroup("more", [Unavailable("Ollama stopped.")])]
        )

    monkeypatch.setattr(cli, "app", fail)
    assert blast(monkeypatch) == 1
    assert capsys.readouterr().err.split("\n\n") == ["\nNeo4j stopped.", "Ollama stopped.\n"]
