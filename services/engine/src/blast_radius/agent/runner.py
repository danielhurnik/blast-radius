"""Runs the agent graph: starts, pauses, resumes, cancels and recovers runs, and writes their event log.

A run is worked on in legs: from its start, from a decision or from where a process died, to the next brief or to the
end. Between two legs nothing of it is in memory. LangGraph's checkpoint says how far the agent has come, the database
says what a person wants, and :meth:`AgentRunner.recover` goes on from what those two say.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Collection
from contextlib import asynccontextmanager, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from blast_radius.agent.facts import origin_of
from blast_radius.agent.graph import LABELS, Flow, Position
from blast_radius.agent.journal import Journal
from blast_radius.agent.llm import ChatModel
from blast_radius.agent.nodes import Nodes, outcome_of
from blast_radius.agent.state import AgentState, first_state
from blast_radius.agent.transitions import ENDED, Transitions
from blast_radius.errors import BlastError, Conflict, Unavailable
from blast_radius.gate import ModelGate
from blast_radius.graph.store import GraphReader
from blast_radius.hub import EventHub
from blast_radius.models.api import AgentGraph, CreateRunRequest, SignoffRequest, SignoffResponse
from blast_radius.models.domain import ActorKind, Brief, RunSummary, StepName
from blast_radius.models.events import RunStarted
from blast_radius.retrieval.service import Retriever
from blast_radius.settings import Settings
from blast_radius.storage.audit import AuditLog
from blast_radius.storage.db import Database
from blast_radius.storage.runs import RecordedDecision, RunRecord, RunStore
from blast_radius.tracing import Tracing

log = logging.getLogger("blast_radius.agent")

MAX_RESUMES = 2
"""How often a run goes on by itself after the process has died. A step that kills the process would do it for ever."""

_OLLAMA_STARTS_S = 60.0
"""After a restart of the computer, Ollama may be up later than we are."""


@dataclass(frozen=True, slots=True)
class AgentDeps:
    settings: Settings
    db: Database
    runs: RunStore
    audit: AuditLog
    graph: GraphReader
    retriever: Callable[[], Awaitable[Retriever]]
    """A function, because opening the embedder asks Ollama for its digest, and Ollama may start after the API."""
    chat: ChatModel
    hub: EventHub
    gate: ModelGate
    tracing: Tracing
    checkpoints: Path


@dataclass(frozen=True, slots=True)
class _Leg:
    run: RunRecord
    reason: Literal["start", "signoff", "restart"]
    step: StepName
    work: AgentState | RecordedDecision | None
    """What the graph is given. None if the checkpoint has everything."""

    @property
    def needs_model(self) -> bool:
        """The last step does not, and neither does the way there from a decision that ends the run."""
        if self.step == "signoff" and self.run.decision:
            return outcome_of(self.run.decision.decision, self.run.revision) is None
        return self.step != "finalize"


class AgentRunner:
    def __init__(self, deps: AgentDeps, flow: Flow) -> None:
        self._deps = deps
        self._flow = flow
        self._change = Transitions(deps.db, deps.runs, deps.audit, deps.gate)
        self._legs: dict[asyncio.Task[None], str] = {}
        """The tasks that are at work or in the queue, and the run that each belongs to."""

    @classmethod
    async def open(cls, deps: AgentDeps) -> Self:
        """Open the checkpoint file and compile the graph. Touches neither Neo4j nor Ollama."""
        nodes = Nodes(
            journal=Journal(deps.db, deps.runs, deps.hub),
            graph=deps.graph,
            retriever=deps.retriever,
            chat=deps.chat,
            settings=deps.settings,
        )
        return cls(deps, await Flow.open(deps.checkpoints, nodes))

    async def close(self) -> None:
        """Stop without losing anything: running legs are interrupted and picked up again by :meth:`recover`."""
        await _stop(self._legs)
        await self._flow.close()

    # -- what people do -----------------------------------------------------------------------------------------------

    async def submit(self, request: CreateRunRequest, *, actor: ActorKind) -> RunSummary:
        """Store a new run and start it in the background."""
        run = await self._change.create(request, actor=actor, chat=self._deps.chat)
        self._begin(_Leg(run, "start", "retrieve", first_state(run)))
        await self._deps.hub.publish()
        return run.summary()

    async def decide(self, run_id: str, request: SignoffRequest, *, actor: ActorKind) -> SignoffResponse:
        """Record a decision on the pending brief and resume the run with it.

        Raises ``StaleSignoff`` when the interrupt or the brief is no longer the pending one, and ``Conflict`` when
        the checker gave up on the brief and the reviewer did not acknowledge that.
        """
        run = await self._deps.runs.record(run_id)
        if run.pending and request.decision == "bounce" and outcome_of("bounce", run.revision) is None:
            # Say now that there can be no next plan. The reviewer can still approve this one.
            self._refuse_another_model(run)
            await origin_of(self._deps.graph, run.snapshot)
        entry, decided = await self._change.decide(run_id, request, actor=actor)
        if decided:
            self._begin(_Leg(decided, "signoff", "signoff", decided.decision))
        await self._deps.hub.publish()
        return SignoffResponse(decision=request.decision, audit=entry)

    async def cancel(self, run_id: str, *, actor: ActorKind) -> RunSummary:
        """Stop a run that is queued, running or waiting for a decision. Raises ``Conflict`` if it has ended."""
        await self._change.ask_to_cancel(run_id, actor=actor)
        await _stop([leg for leg, id in self._legs.items() if id == run_id])
        run = await self._change.cancel(run_id)
        await self._deps.hub.publish()
        return run.summary()

    async def purge(self, run_id: str, *, actor: ActorKind) -> None:
        """Delete a finished run with its events, checkpoints and spans. Its audit rows stay, plus one more."""
        if (await self._deps.runs.record(run_id)).status not in ENDED:
            raise Conflict("This run has not ended yet. Cancel it first.")
        await self._flow.forget(run_id)
        await self._deps.tracing.delete(run_id)
        await self._change.delete(run_id, actor=actor)
        await self._deps.hub.publish()

    async def wait(self, run_id: str) -> RunSummary:
        """Return when the run needs a decision or has ended. For the command line and tests."""
        hub = self._deps.hub
        while True:
            seen = hub.version
            run = await self._deps.runs.record(run_id)
            if run.status not in ("queued", "running") or hub.closing:
                return run.summary()
            await hub.wait(seen, 10)

    def describe(self) -> AgentGraph:
        """The compiled graph, as LangGraph describes it."""
        return self._flow.describe()

    # -- after a restart ----------------------------------------------------------------------------------------------

    async def recover(self) -> None:
        """Continue what a previous process left behind. Called once, after the services answer."""
        for run in await self._deps.runs.with_status("queued", "running", "awaiting_signoff"):
            async with self._fails_with(run.id):
                await self._pick_up(run)
        await self._deps.hub.publish()

    async def _pick_up(self, run: RunRecord) -> None:
        if run.cancel_asked:
            await self._change.cancel(run.id)
            return
        position = await self._flow.position(run.id)
        if position is None:
            has_started = any(isinstance(event, RunStarted) for event in await self._deps.runs.events(run.id))
            leg = _Leg(run, "restart" if has_started else "start", "retrieve", first_state(run))
        elif position.question is None and position.step is not None:
            leg = _Leg(run, "restart", position.step, None)
        elif run.decision and run.decision.interrupt_id == position.question:
            leg = _Leg(run, "restart", "signoff", run.decision)
        elif run.pending and run.pending.interrupt_id == position.question:
            await self._change.ask_again(run.id)
            return
        else:  # the graph has stopped, and only we did not get to say so
            await self._change.resume(run, reason="restart", step=position.step or "finalize")
            await self._settle(run.id, position)
            return

        if run.auto_resumes >= MAX_RESUMES and leg.reason == "restart":
            raise Conflict(
                f"Blast Radius has stopped {MAX_RESUMES + 1} times while it worked on this run, the last time at the "
                f"step '{LABELS[leg.step]}', so it does not try again. Look into .local/logs, then start a new run."
            )
        if leg.needs_model:
            await self._change.queue(run.id)
        self._begin(leg)

    # -- the work -----------------------------------------------------------------------------------------------------

    def _begin(self, leg: _Leg) -> None:
        """Does not await anything. Otherwise somebody could cancel the run before there is a task to stop."""
        task = asyncio.create_task(self._work(leg), name=f"run {leg.run.id}")
        self._legs[task] = leg.run.id
        task.add_done_callback(self._legs.pop)

    async def _work(self, leg: _Leg) -> None:
        run = leg.run
        async with self._fails_with(run.id):
            async with self._deps.gate.turn() if leg.needs_model else nullcontext():
                if leg.reason == "start":
                    await self._change.start(run, model_digest=await self._loaded_model())
                else:
                    await self._change.resume(run, reason=leg.reason, step=leg.step)
                await self._deps.hub.publish()
                if leg.needs_model:
                    self._refuse_another_model(run)
                if leg.needs_model and leg.reason == "restart":
                    await self._wait_for_ollama()
                with self._deps.tracing.run(run.id):
                    position = await self._flow.run(run.id, leg.work)
            await self._settle(run.id, position)
        await self._deps.hub.publish()

    async def _settle(self, run_id: str, position: Position) -> None:
        """The graph has stopped. Make that the state of the run."""
        if position.question is not None:
            await self._change.ask(run_id, Brief.model_validate(position.state["brief"]), position.question)
        else:
            await self._change.finish(run_id, position.state["outcome"])

    @asynccontextmanager
    async def _fails_with(self, run_id: str) -> AsyncIterator[None]:
        """What goes wrong inside ends this run, and says why. It must not touch the others."""
        try:
            yield
        except BlastError as error:
            await self._change.fail(run_id, error.message)
        except Exception as error:
            log.exception("Run %s has failed", run_id)
            # The name of the error only, because messages can quote the contents of files.
            message = f"Something broke inside the agent ({type(error).__name__}). See .local/logs."
            await self._change.fail(run_id, message)

    def _refuse_another_model(self, run: RunRecord) -> None:
        chat = self._deps.chat
        if (run.provider, run.model) != (chat.provider, chat.name):
            raise Conflict(
                f"This run was started with {run.model}, but Blast Radius now uses {chat.name}. The same model has to "
                "write all of a run, so start a new one."
            )

    async def _loaded_model(self) -> str | None:
        try:
            return await self._deps.chat.digest()
        except Unavailable:
            return None  # the first step that needs Ollama says so

    async def _wait_for_ollama(self) -> None:
        with suppress(TimeoutError):
            async with asyncio.timeout(_OLLAMA_STARTS_S):
                while True:
                    with suppress(Unavailable):
                        await self._deps.chat.digest()
                        return
                    await asyncio.sleep(0.5)


async def _stop(legs: Collection[asyncio.Task[None]]) -> None:
    for leg in legs:
        if not leg.cancelling():  # a second request would disturb it while it is cleaning up after the first
            leg.cancel()
    if legs:
        await asyncio.wait(legs)
