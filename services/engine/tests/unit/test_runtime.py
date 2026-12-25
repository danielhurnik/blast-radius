"""Ports, the lock of the project folder, and the promise that nothing we start outlives us."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from pathlib import Path

import psutil
import pytest

from blast_radius.errors import Unavailable
from blast_radius.paths import Paths
from blast_radius.runtime import ports
from blast_radius.runtime.instance import announce, only_instance, running
from blast_radius.runtime.leftovers import end, ours

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def python(code: str, *args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-X", "utf8", "-c", textwrap.dedent(code), *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        creationflags=_NO_WINDOW,
    )


def first_line(process: subprocess.Popen[str]) -> str:
    assert process.stdout is not None
    return process.stdout.readline().strip()


def finish(process: subprocess.Popen[str]) -> None:
    process.kill()
    process.communicate(timeout=10)


def gone(pid: int, within: float = 5.0) -> bool:
    deadline = time.monotonic() + within
    while psutil.pid_exists(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


# -- ports ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def taken_port() -> Iterator[int]:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        yield listener.getsockname()[1]


def test_a_port_in_use_is_skipped(taken_port: int) -> None:
    assert not ports.is_free(taken_port)
    found = ports.first_free(taken_port)
    assert taken_port < found < taken_port + ports.TRIES


def test_no_free_port_is_an_error_that_says_what_to_do(taken_port: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ports, "TRIES", 1)
    with pytest.raises(Unavailable, match="npm run doctor"):
        ports.first_free(taken_port)


# -- one instance -----------------------------------------------------------------------------------------------------

HOLD_THE_LOCK = """
    import sys
    from pathlib import Path
    from blast_radius.paths import Paths
    from blast_radius.runtime.instance import announce, only_instance
    paths = Paths(Path(sys.argv[1]))
    with only_instance(paths) as alone:
        announce(paths, api_port=8787, bolt_port=17687)
        print(alone, flush=True)
        sys.stdin.read()
"""


def test_a_second_start_finds_the_first(tmp_path: Path) -> None:
    paths = Paths(tmp_path)
    first = python(HOLD_THE_LOCK, str(tmp_path))
    try:
        assert first_line(first) == "True"
        with only_instance(paths) as alone:
            assert not alone
            found = running(paths)
        assert found is not None
        assert found.url == "http://127.0.0.1:8787"
    finally:
        finish(first)


def test_a_crash_leaves_neither_a_lock_nor_a_running_instance_behind(tmp_path: Path) -> None:
    paths = Paths(tmp_path)
    first = python(HOLD_THE_LOCK, str(tmp_path))
    assert first_line(first) == "True"
    end([psutil.Process(first.pid)])
    finish(first)
    assert (paths.run / "instance.json").is_file()
    assert running(paths) is None
    with only_instance(paths) as alone:
        assert alone
    assert not (paths.run / "instance.json").exists()


def test_a_recycled_process_id_is_not_taken_for_ours(tmp_path: Path) -> None:
    paths = Paths(tmp_path)
    paths.run.mkdir(parents=True)
    me = announce(paths, api_port=8787, bolt_port=17687)
    assert running(paths) == me
    record = paths.run / "instance.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "started": me.started - 3600}))
    assert running(paths) is None


# -- nothing outlives us ----------------------------------------------------------------------------------------------

START_A_CHILD_AND_WAIT = """
    import os, subprocess, sys, time
    from blast_radius.runtime.job import ends_with_us
    code = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, creationflags=0x08000000)
    ends_with_us(child)
    print(os.getpid(), child.pid, int(child.stdout.readline()), flush=True)
    time.sleep(60)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are a Windows feature")
@pytest.mark.parametrize("victim", ["interpreter", "launcher"])
def test_services_end_when_the_supervisor_is_killed_without_warning(victim: str) -> None:
    """In a virtual environment every Python is two processes. Whichever is killed, nothing may stay behind."""
    supervisor = python(START_A_CHILD_AND_WAIT)
    try:
        interpreter, *service = map(int, first_line(supervisor).split())
        assert all(psutil.pid_exists(pid) for pid in service)
        psutil.Process(interpreter if victim == "interpreter" else supervisor.pid).kill()
        assert all(gone(pid) for pid in service)
    finally:
        finish(supervisor)


def test_leftovers_are_found_by_folder_and_command(tmp_path: Path) -> None:
    """The process pretends to be a server of this folder; the one of another folder must be left alone."""
    here, elsewhere = Paths(tmp_path / "here"), Paths(tmp_path / "elsewhere")
    for paths in (here, elsewhere):
        (paths.neo4j).mkdir(parents=True)
    code = "import time; time.sleep(60)"
    started = [
        subprocess.Popen(
            [sys.executable, "-c", code, "blast_radius", "serve"], cwd=paths.neo4j, creationflags=_NO_WINDOW
        )
        for paths in (here, elsewhere)
    ]
    try:
        # This interpreter lives in the .local folder of the real project, so that is where both belong to.
        real = Paths(Path(sys.executable).parents[3])
        assert {process.pid for process in started} <= {process.pid for process in ours(real)}
        assert ours(here) == []
        end([psutil.Process(started[0].pid)])
        assert gone(started[0].pid)
        assert started[1].poll() is None
    finally:
        for process in started:
            process.kill()
            process.wait(timeout=10)


def test_the_one_who_asks_is_not_a_leftover() -> None:
    real = Paths(Path(sys.executable).parents[3])
    assert os.getpid() not in {process.pid for process in ours(real)}
