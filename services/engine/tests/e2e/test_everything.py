"""The real program, from the first command to the last one. Only the two models are replaced by canned answers.

    npm run test:e2e

It works in a project folder of its own, so nothing that the user has stored is seen or changed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import psutil
import pytest

from blast_radius.models.domain import RunDetail, RunSummary
from tests.repositories import make_repository
from tests.serving import free_port

ROOT = Path(__file__).resolve().parents[4]
INSTALLED = (".local/neo4j/dist", "apps/web/dist", "fixtures", "evals")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

TICKET = "Statement total is a cent off\n\nThe total of a statement differs from the sum of its xylophone lines."


@contextmanager
def project_folder(folder: Path) -> Iterator[dict[str, str]]:
    """A folder that shares with this one what setup has installed. Yields the environment for commands in it."""
    links = [folder / name for name in INSTALLED if (ROOT / name).is_dir()]
    for link in links:
        link.parent.mkdir(parents=True, exist_ok=True)
        _link(ROOT / link.relative_to(folder), link)
    try:
        ports = {"BLAST_API_PORT": str(free_port()), "BLAST_BOLT_PORT": str(free_port())}
        yield {**os.environ, **ports, "BLAST_ROOT": str(folder)}
    finally:
        for link in links:
            link.rmdir()  # The link and not what it points to. Whoever cleans up later must not get in there.


def _link(target: Path, link: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))  # needs no special rights, unlike a symbolic link
    else:
        link.symlink_to(target, target_is_directory=True)


class Program:
    """A command that keeps running, and what it has printed so far."""

    def __init__(self, env: dict[str, str], *arguments: str) -> None:
        self.lines: list[str] = []
        self.process = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "blast_radius", *arguments],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            creationflags=_NO_WINDOW,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        with self.process.stdout as said:
            self.lines += (line.rstrip() for line in said)

    def wait_for(self, text: str, seconds: float = 90) -> str:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            found = next((line for line in self.lines if text in line), None)
            if found is not None:
                return found
            if self.process.poll() is not None:
                break
            time.sleep(0.1)
        raise AssertionError(f"It never said {text!r}:\n" + "\n".join(self.lines))


@dataclass
class Session:
    """Blast Radius while it runs, as somebody at the keyboard sees it."""

    folder: Path
    env: dict[str, str]
    program: Program

    @property
    def url(self) -> str:
        return self.program.wait_for("Page: ").removeprefix("Page: ")

    def blast(self, *arguments: str, stdin: str = "") -> str:
        done = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "blast_radius", *arguments],
            env=self.env,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            creationflags=_NO_WINDOW,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    def runs(self) -> list[RunSummary]:
        reply = httpx.get(f"{self.url}/api/runs", trust_env=False)
        return [RunSummary.model_validate(run) for run in reply.json()]

    def waiting(self, run_id: str, revision: int = 1) -> RunDetail:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            run = RunDetail.model_validate(httpx.get(f"{self.url}/api/runs/{run_id}", trust_env=False).json())
            if run.status == "awaiting_signoff" and run.pending and run.pending.revision == revision:
                return run
            time.sleep(0.1)
        raise AssertionError(f"Run {run_id} does not wait for a decision on revision {revision}.")

    def approve_in_the_page(self, run: RunDetail) -> None:
        assert run.pending is not None
        reply = httpx.post(
            f"{self.url}/api/runs/{run.id}/signoff",
            json={
                "decision": "approve",
                "interrupt_id": run.pending.interrupt_id,
                "brief_sha256": run.pending.brief_sha256,
                "reviewer": "Eva",
            },
            headers={"sec-fetch-site": "same-origin", "origin": self.url},
            trust_env=False,
        )
        assert reply.status_code == 200, reply.text


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Session]:
    folder = tmp_path_factory.mktemp("project")
    with project_folder(folder) as env:
        program = Program(env, "up", "--scripted", "--no-open")
        try:
            program.wait_for("Ready.")
            yield Session(folder, env, program)
        finally:
            _end(program.process)


def _end(process: subprocess.Popen[str]) -> list[psutil.Process]:
    """Kill it the way the task manager does. Returns what it had started and what is still there after ten seconds."""
    if process.poll() is not None:
        return []
    started = psutil.Process(process.pid).children(recursive=True)
    process.kill()
    process.wait()
    _, alive = psutil.wait_procs(started, timeout=10)
    for left in alive:
        left.kill()
    return alive


def test_the_demo_plays_to_its_end_in_a_browser(tmp_path: Path) -> None:
    """The page may not report an error and may not ask anything but this computer; ``capture.mjs`` checks both."""
    node = shutil.which("node")
    assert node is not None
    with project_folder(tmp_path) as env:
        done = subprocess.run(
            [node, str(ROOT / "tools" / "capture.mjs"), "--scripted", "--pace", "0.2"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=240,
            creationflags=_NO_WINDOW,
        )
    said = done.stdout + done.stderr
    assert done.returncode == 0, said
    for part in ("has planted a file", "The brief goes back", "is gone. Process", "chain is intact", "Your turn."):
        assert part in said, said


def test_a_ticket_from_the_first_command_to_the_last(session: Session) -> None:
    assert "ledger@" in session.blast("snapshots")
    said = session.blast("run", "-", stdin=TICKET)
    assert "Statement total is a cent off" in said
    assert "**No model was used.**" in said
    run_id = session.runs()[0].id

    session.blast("bounce", run_id, "Say who has to be told.", "--name", "Eva")
    session.waiting(run_id, revision=2)
    assert "row 3 of the audit log" in session.blast("approve", run_id)
    assert "revision 2" in session.blast("show", run_id)
    assert "chain intact" in session.blast("audit")


def test_nothing_is_left_of_a_deleted_run(session: Session) -> None:
    run_id = next(run.id for run in session.runs() if run.status == "approved")
    files = [file for file in (session.folder / ".local" / "data").iterdir() if file.is_file()]
    assert any(b"xylophone" in file.read_bytes() for file in files)
    session.blast("purge", run_id)
    assert not [file.name for file in files if file.exists() and b"xylophone" in file.read_bytes()]


def test_another_agent_gets_the_brief_when_a_person_has_approved_it(session: Session) -> None:
    before = {run.id for run in session.runs()}
    with ThreadPoolExecutor() as pool:
        answer = pool.submit(session.blast, "ask", "-", stdin=TICKET)
        deadline = time.monotonic() + 30
        while not (new := [run for run in session.runs() if run.id not in before]):
            assert time.monotonic() < deadline
            time.sleep(0.1)
        run = session.waiting(new[0].id)
        assert run.kind == "a2a"
        time.sleep(1)
        assert not answer.done(), "nobody has decided yet"
        session.approve_in_the_page(run)
        assert "# Statement total is a cent off" in answer.result(timeout=30)


def test_a_repository_of_ones_own(session: Session, tmp_path: Path) -> None:
    shop = make_repository(
        tmp_path / "shop", {"price.py": "def price():\n    return 1\n", "cart.py": "from price import price\n"}
    )
    assert "shop@" in session.blast("index", str(shop))
    assert "shop@" in session.blast("snapshots")
    said = session.blast("run", "-", stdin="The price is wrong\n\nA cart shows the wrong price.")
    assert "`price.py`" in said


def test_nothing_keeps_running_when_it_is_killed_and_nothing_is_lost(session: Session) -> None:
    waiting = session.blast("run", "-", stdin=TICKET)
    assert "Decide with" in waiting
    run_id = session.runs()[0].id
    assert _end(session.program.process) == []

    session.program = Program(session.env, "up", "--scripted", "--no-open")
    session.program.wait_for("Ready.")
    assert session.waiting(run_id).brief is not None
    assert "approve: recorded" in session.blast("approve", run_id)
