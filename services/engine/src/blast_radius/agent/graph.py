"""The agent as a LangGraph graph, and the file in which LangGraph saves it.

    retrieve -> analyse -> plan -> critic -> signoff -> finalize

``critic`` and ``signoff`` decide themselves where to go next, and both can go back to ``plan``. The state is saved
after every step. At ``signoff`` the graph stops until somebody has decided, which may be in another process.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Self, cast

import aiosqlite
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from blast_radius.agent.nodes import Nodes
from blast_radius.agent.state import AgentState
from blast_radius.models.api import AgentEdge, AgentGraph, AgentNode
from blast_radius.models.domain import StepName
from blast_radius.storage.db import PRAGMAS
from blast_radius.storage.runs import RecordedDecision

LABELS: dict[StepName, str] = {
    "retrieve": "Search",
    "analyse": "Judge the evidence",
    "plan": "Plan",
    "critic": "Check",
    "signoff": "Decision",
    "finalize": "Finish",
}

_RECURSION_LIMIT = 25
"""Steps. The longest way takes 24: two, then three revisions with three plans each, then one."""


@dataclass(frozen=True, slots=True)
class Position:
    """How far a run has come."""

    state: AgentState
    step: StepName | None
    """The step that comes next, or the last one if only its result has been saved. None if the graph has ended."""
    question: str | None
    """Id of the interrupt that waits for a decision."""


class Flow:
    def __init__(self, conn: aiosqlite.Connection, saver: AsyncSqliteSaver, nodes: Nodes) -> None:
        self._conn = conn
        self._saver = saver
        self._graph = _compile(nodes, saver)

    @classmethod
    async def open(cls, path: Path, nodes: Nodes) -> Self:
        conn = await aiosqlite.connect(path)
        try:
            for pragma in PRAGMAS:
                await conn.execute(f"PRAGMA {pragma}")
            saver = AsyncSqliteSaver(conn)
            await saver.setup()
            return cls(conn, saver, nodes)
        except BaseException:
            # The connection has its own thread, and Python does not exit while that thread is waiting for work.
            await conn.close()
            raise

    async def close(self) -> None:
        await self._conn.close()

    async def run(self, run_id: str, work: AgentState | RecordedDecision | None) -> Position:
        """Work until the graph pauses or ends. ``work`` is the state to begin with, the answer to the question, or
        None to go on where another process has stopped."""
        given = (
            Command[str](resume={work.interrupt_id: work.model_dump()}) if isinstance(work, RecordedDecision) else work
        )
        try:
            stopped = await self._graph.ainvoke(given, _config(run_id), durability="sync", version="v2")
        except asyncio.CancelledError as cancelled:
            # LangGraph may still be saving. In that case it hands over the task that does it.
            saving = [task for task in cancelled.args if isinstance(task, asyncio.Task)]
            await asyncio.gather(*saving, return_exceptions=True)
            raise
        question = stopped.interrupts[0].id if stopped.interrupts else None
        return Position(stopped.value, "signoff" if question else None, question)

    async def position(self, run_id: str) -> Position | None:
        """None if nothing of this run has been saved."""
        found = await self._graph.aget_state(_config(run_id))
        if found.created_at is None:
            return None
        # `found.next` is no sign of the end. It is empty as well after a step has done its work and before the
        # checkpoint with the next step is written.
        step = found.tasks[0].name if found.tasks else None
        return Position(
            state=cast(AgentState, found.values),
            step=cast(StepName, "retrieve" if step == START else step) if step else None,
            question=found.interrupts[0].id if found.interrupts else None,
        )

    async def forget(self, run_id: str) -> None:
        """Afterwards nothing of the run can be read in the files any more."""
        await self._saver.adelete_thread(run_id)
        async with self._saver.lock:  # SQLite refuses to do this while a statement of the same connection is open
            await self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def describe(self) -> AgentGraph:
        drawn = self._graph.get_graph()
        return AgentGraph(
            nodes=[
                AgentNode(id=cast(StepName, node.id), label=node.metadata["label"])
                for node in drawn.nodes.values()
                if node.metadata
            ],
            edges=[
                AgentEdge(source=edge.source, target=edge.target, conditional=edge.conditional) for edge in drawn.edges
            ],
        )


def _compile(nodes: Nodes, saver: AsyncSqliteSaver) -> CompiledStateGraph[AgentState, None, AgentState, AgentState]:
    graph = StateGraph(AgentState)
    graph.add_node("retrieve", nodes.retrieve, metadata={"label": LABELS["retrieve"]})
    graph.add_node("analyse", nodes.analyse, metadata={"label": LABELS["analyse"]})
    graph.add_node("plan", nodes.plan, metadata={"label": LABELS["plan"]})
    graph.add_node("critic", nodes.critic, metadata={"label": LABELS["critic"]})
    graph.add_node("signoff", nodes.signoff, metadata={"label": LABELS["signoff"]})
    graph.add_node("finalize", nodes.finalize, metadata={"label": LABELS["finalize"]})
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "analyse")
    graph.add_edge("analyse", "plan")
    graph.add_edge("plan", "critic")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=saver)


def _config(run_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": run_id}, "recursion_limit": _RECURSION_LIMIT}
