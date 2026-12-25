"""The ``blast`` command. ``tools/blast.mjs`` starts it with the project's own Python.

``up`` and ``demo`` run everything; the other commands talk to the instance that is running.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import stat
import sys
import webbrowser
from collections.abc import Awaitable, Callable, Coroutine
from contextlib import aclosing
from pathlib import Path
from typing import Annotated, Any

import typer

from blast_radius.api import autopilot
from blast_radius.client import BlastClient
from blast_radius.errors import BlastError, Unavailable
from blast_radius.models.api import CreateRunRequest, SignoffRequest
from blast_radius.models.domain import Decision
from blast_radius.models.events import SignoffRequested
from blast_radius.runtime.egress import refuse_remote_connections
from blast_radius.settings import Settings, load_settings, project_paths
from blast_radius.terminal import event_line, printable, run_line

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    help="Paste a ticket, get a cited brief of what the change touches. Everything runs on this computer.",
)

NoOpen = Annotated[bool, typer.Option("--no-open", help="Do not open the browser.")]
Scripted = Annotated[
    bool, typer.Option("--scripted", help="Canned answers instead of the models. Everything they write is marked.")
]
RunId = Annotated[str, typer.Argument(help="Id of the run, as `blast runs` shows it.")]


def _say(text: str, *, err: bool = False) -> None:
    """The only way to the terminal, because what is printed may come from a ticket, a file name or a model."""
    typer.echo(printable(text), err=err)


def main() -> None:
    refuse_remote_connections()
    try:
        app()
    except* BlastError as problems:
        for problem in _flatten(problems):
            _say(f"\n{problem}", err=True)
        sys.exit(1)


def _flatten(group: BaseExceptionGroup[Any]) -> list[BaseException]:
    found: list[BaseException] = []
    for error in group.exceptions:
        found += _flatten(error) if isinstance(error, BaseExceptionGroup) else [error]
    return found


# ---------------------------------------------------------------------------------------------------------------------
# Running everything
# ---------------------------------------------------------------------------------------------------------------------


@app.command()
def up(no_open: NoOpen = False, scripted: Scripted = False) -> None:
    """Start Neo4j, Ollama and the page, and keep them running until Ctrl+C."""
    from blast_radius.demo.repository import index_demo_repository
    from blast_radius.runtime.stack import Stack

    async def stay(stack: Stack) -> None:
        await stack.ready()
        await index_demo_repository(stack.client, project_paths())
        _say("Ready. Ctrl+C stops everything.")
        await asyncio.Event().wait()

    _run_stack(load_settings(), stay, no_open=no_open, scripted=scripted)


@app.command()
def demo(
    crash: Annotated[bool, typer.Option("--crash", help="Only the part in which the API is killed.")] = False,
    no_open: NoOpen = False,
    scripted: Scripted = False,
    exit_when_done: Annotated[bool, typer.Option("--exit-when-done", help="Stop everything at the end.")] = False,
    pace: Annotated[float, typer.Option(min=0.0, max=5.0, help="Time for reading: 0 is none, 2 is double.")] = 1.0,
) -> None:
    """Start everything and play the demo. Nobody has to touch anything."""
    from blast_radius.demo.autopilot import Autopilot, TakenOver
    from blast_radius.runtime.stack import Stack

    async def play(stack: Stack) -> None:
        try:
            await Autopilot(stack, project_paths(), say=_say, pace=pace).play("crash" if crash else "tour")
        except TakenOver:
            _say("You have taken over. The page is yours.")
        if not exit_when_done:
            _say("The page stays open for you. Ctrl+C stops everything.")
            await asyncio.Event().wait()

    settings = load_settings().model_copy(update={"demo": True})
    _run_stack(settings, play, no_open=no_open, scripted=scripted)


def _run_stack(settings: Settings, work: Callable[[Any], Awaitable[None]], *, no_open: bool, scripted: bool) -> None:
    from blast_radius.runtime.instance import only_instance, running
    from blast_radius.runtime.stack import Stack

    show = not no_open and sys.stdout.isatty()
    paths = project_paths()

    async def run() -> None:
        async with Stack.open(settings, paths, scripted=scripted, say=_say) as stack:
            _say(f"Page: {stack.url}")
            if show:
                webbrowser.open(stack.url)
            await work(stack)

    with only_instance(paths) as alone:
        if not alone:
            found = running(paths)
            _say(f"Blast Radius is already running{f': {found.url}' if found else ''}. `npm run stop` ends it.")
            if found and show:
                webbrowser.open(found.url)
            return
        try:
            asyncio.run(run())
        except KeyboardInterrupt:
            _say("Stopped.")


@app.command(hidden=True)
def serve(scripted: Scripted = False, supervised: Annotated[bool, typer.Option("--supervised")] = False) -> None:
    """Only the API. Neo4j and Ollama have to be running."""
    from blast_radius.api.server import serve as run_server

    run_server(
        load_settings(),
        project_paths(),
        scripted=scripted,
        supervised=supervised,
        autopilot_token=os.environ.get(autopilot.VARIABLE),
    )


@app.command(name="eval")
def evaluate(
    cases: Annotated[
        list[str] | None,
        typer.Argument(help="ledger, flask, requests, hono, or the folder of a git repository. Default: ledger."),
    ] = None,
    dev: Annotated[bool, typer.Option("--dev", help="The cases of the demo that development may look at.")] = False,
    judgement: Annotated[bool, typer.Option("--judgement", help="Measure the language model instead.")] = False,
) -> None:
    """Measure the search against real commits, or, with --judgement, the language model."""
    from blast_radius.evals import command
    from blast_radius.evals.tables import on_the_model, summary
    from blast_radius.runtime.instance import only_instance

    paths = project_paths()
    with only_instance(paths) as alone:
        if not alone:
            raise Unavailable("Blast Radius is running. End it with `npm run stop` first.")
        wanted = command.recognise(paths, cases or [])
        if judgement:
            judged = asyncio.run(command.run_judgement(load_settings(), paths, wanted, dev=dev, say=_say))
            _say(f"\n{on_the_model(judged)}\n")
            return
        reports = asyncio.run(command.run(load_settings(), paths, wanted, dev=dev, say=_say))
    _say(f"\n{summary(reports)}\n")
    for report in reports:
        _say(f"{report.dataset.title}\n" + "\n".join(f"  {sentence}" for sentence in report.statement) + "\n")


@app.command()
def stop() -> None:
    """End everything that was started from this folder, however it was left behind."""
    from blast_radius.runtime.leftovers import end, ours

    found = ours(project_paths())
    end(found)
    _say(f"Ended {len(found)} processes." if found else "Nothing was running.")


@app.command()
def doctor() -> None:
    """Check everything that is needed. Changes nothing."""
    from blast_radius.runtime.doctor import examine

    checks = asyncio.run(examine(load_settings(), project_paths()))
    for check in checks:
        fix = f"\n{'':<18}fix: {check.fix}" if check.fix else ""
        _say(f"[{check.state.upper():^4}] {check.name:<10} {check.detail}{fix}")
    failed = sum(check.state == "fail" for check in checks)
    _say(f"\nTo fix: {failed}." if failed else "\nEverything is in place.")
    raise typer.Exit(1 if failed else 0)


@app.command()
def reset(yes: Annotated[bool, typer.Option("--yes", help="Do not ask.")] = False) -> None:
    """Delete everything that was stored: index, runs, audit log. What setup has installed stays."""
    from blast_radius.runtime.instance import only_instance

    paths = project_paths()
    stored = [paths.data, paths.neo4j / "instance", paths.neo4j_auth, paths.demo_repo.parent]
    with only_instance(paths) as alone:
        if not alone:
            raise Unavailable("Blast Radius is running. End it with `npm run stop` first.")
        if not yes:
            typer.confirm("Delete the index, all runs and the audit log?", abort=True)
        for place in stored:
            if place.is_dir():
                shutil.rmtree(place, onexc=_remove_read_only)
            else:
                place.unlink(missing_ok=True)
    _say("Deleted. The next start builds the index again.")


def _remove_read_only(remove: Callable[..., object], path: str, error: BaseException) -> None:
    """Git makes its object files read-only, and Windows then refuses to delete them."""
    if not isinstance(error, PermissionError):
        raise error
    os.chmod(path, stat.S_IWRITE)  # noqa: PTH101
    remove(path)


# ---------------------------------------------------------------------------------------------------------------------
# Using the instance that is running
# ---------------------------------------------------------------------------------------------------------------------


def _address() -> str:
    from blast_radius.runtime.instance import running

    found = running(project_paths())
    if found is None:
        raise Unavailable("Blast Radius is not running. Start it with `npm start`.")
    return found.url


def _ask(question: Callable[[BlastClient], Coroutine[Any, Any, None]]) -> None:
    address = _address()

    async def talk() -> None:
        async with BlastClient(address) as client:
            await question(client)

    asyncio.run(talk())


@app.command()
def index(
    path: Annotated[Path, typer.Argument(help="Folder of a local git repository.", exists=True, file_okay=False)],
    ref: Annotated[str, typer.Option(help="Commit, branch or tag.")] = "HEAD",
) -> None:
    """Index one commit of a repository."""

    async def ask(client: BlastClient) -> None:
        ingest = await client.index(str(path.resolve()), ref)
        while ingest.status in ("pending", "running"):
            await asyncio.sleep(0.3)
            ingest = await client.ingest(ingest.id)
        for step in ingest.steps:
            counts = ", ".join(f"{count} {name.replace('_', ' ')}" for name, count in step.counts.items())
            _say(f"{step.name:<9} {step.status:<8} {(step.ms or 0) / 1000:6.1f} s  {counts}")
        if ingest.status == "failed":
            raise Unavailable(ingest.error or "Indexing has failed.")
        _say(f"\n{ingest.snapshot}")

    _ask(ask)


@app.command()
def snapshots() -> None:
    """List what is indexed."""

    async def ask(client: BlastClient) -> None:
        for found in await client.snapshots():
            _say(f"{found.id:<40} {found.files:>6} files {found.symbols:>7} symbols  {found.ref}")

    _ask(ask)


@app.command()
def run(
    ticket: Annotated[typer.FileText, typer.Argument(help="Text file with the ticket, or - for standard input.")],
    snapshot: Annotated[str, typer.Option(help="What `blast snapshots` lists. Default: the newest.")] = "",
) -> None:
    """Analyse a ticket. Ends when the brief waits for a decision."""

    text = ticket.read()

    async def ask(client: BlastClient) -> None:
        target = snapshot or next((found.id for found in await client.snapshots()), None)
        if target is None:
            raise Unavailable("Nothing is indexed yet. Run `npm run blast index <folder>` first.")
        started = await client.start_run(CreateRunRequest(snapshot=target, ticket=text))
        async with aclosing(client.events(started.id)) as events:
            async for event in events:
                line = event_line(event)
                if line:
                    _say(line)
                if isinstance(event, SignoffRequested):
                    break
        _say(f"\n{await client.brief(started.id)}")
        _say(f'Decide with `blast approve {started.id}` or `blast bounce {started.id} "what is missing"`.')

    _ask(ask)


@app.command(name="ask")
def ask_as_agent(
    ticket: Annotated[typer.FileText, typer.Argument(help="Text file with the ticket, or - for standard input.")],
    repository: Annotated[str, typer.Option(help="Needed when more than one is indexed.")] = "",
) -> None:
    """Hand over a ticket like another agent would, over A2A, and wait until a person has approved the brief."""
    from blast_radius.a2a.client import ask

    _say(asyncio.run(ask(_address(), ticket.read(), repository=repository or None, say=_say)))


@app.command()
def runs() -> None:
    """List the last runs."""

    async def ask(client: BlastClient) -> None:
        for found in await client.runs():
            _say(run_line(found))

    _ask(ask)


@app.command()
def show(run_id: RunId) -> None:
    """Print the brief of a run as Markdown."""

    async def ask(client: BlastClient) -> None:
        _say(await client.brief(run_id))

    _ask(ask)


@app.command()
def approve(
    run_id: RunId,
    name: Annotated[str, typer.Option(help="Shown in the audit log, marked as not verified.")] = "",
    accept_unresolved: Annotated[
        bool, typer.Option("--accept-unresolved", help="Needed when the check has given up on the plan.")
    ] = False,
) -> None:
    """Approve the brief that is waiting."""
    _ask(lambda client: _decide(client, run_id, "approve", name=name, acknowledge=accept_unresolved))


@app.command()
def bounce(
    run_id: RunId,
    reason: Annotated[str, typer.Argument(help="What is wrong or missing. The model reads it.")],
    name: Annotated[str, typer.Option(help="Shown in the audit log, marked as not verified.")] = "",
) -> None:
    """Send the brief back with a reason."""
    _ask(lambda client: _decide(client, run_id, "bounce", name=name, feedback=reason))


async def _decide(
    client: BlastClient, run_id: str, decision: Decision, *, name: str, feedback: str = "", acknowledge: bool = False
) -> None:
    waiting = (await client.run(run_id)).pending
    if waiting is None:
        raise Unavailable("This run is not waiting for a decision.")
    reply = await client.decide(
        run_id,
        SignoffRequest(
            decision=decision,
            feedback=feedback,
            interrupt_id=waiting.interrupt_id,
            brief_sha256=waiting.brief_sha256,
            acknowledge_unresolved=acknowledge,
            reviewer=name,
        ),
    )
    _say(f"{decision}: recorded as row {reply.audit.seq} of the audit log, {reply.audit.hash[:12]}.")


@app.command()
def purge(run_id: RunId) -> None:
    """Delete a finished run with its ticket, events and trace. Its audit rows stay."""

    async def ask(client: BlastClient) -> None:
        await client.purge(run_id)
        _say("Deleted. The audit log keeps its rows: who decided what, and the reasons they gave.")

    _ask(ask)


@app.command()
def audit() -> None:
    """Print the audit log and check its chain of hashes."""

    async def ask(client: BlastClient) -> None:
        for row in await client.audit():
            _say(f"{row.seq:>4}  {row.ts:%Y-%m-%d %H:%M:%S}  {row.event:<16} {row.actor_kind:<10} {row.hash[:12]}")
        check = await client.check_audit()
        _say(f"{check.rows} rows, chain intact." if check.intact else f"Broken at row {check.broken_at}.")

    _ask(ask)
