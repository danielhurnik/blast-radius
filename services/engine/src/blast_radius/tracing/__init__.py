"""Traces: one tree of spans per run, in OpenTelemetry's shape, stored in a local SQLite file.

The provider is private. It is never registered as the global one, so no library can add spans to it, and there is no
exporter that could send them anywhere.
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import StatusCode
from opentelemetry.util.types import AnyValue

from blast_radius.models.domain import Span
from blast_radius.tracing.store import ANSWER, ERROR_MESSAGE, KIND, PROMPT, QUERY_PARAMETER, RUN_ID, SpanStore

__all__ = ["ANSWER", "PROMPT", "QUERY_PARAMETER", "Tracing", "span"]

Kind = Literal["run", "step", "llm", "embedding", "cypher", "other"]


@dataclass(frozen=True, slots=True)
class _Leg:
    """The part of a run that is being worked on in this context: from its start, or from a decision, to a pause."""

    run_id: str
    tracer: trace.Tracer
    offset: int
    """Wall clock minus the precise counter. ``time.time_ns`` alone moves in steps of up to 16 ms on Windows, and most
    queries take less than that."""

    def now(self) -> int:
        return self.offset + time.perf_counter_ns()


_leg: ContextVar[_Leg | None] = ContextVar("traced_leg", default=None)


@contextmanager
def span(name: str, kind: Kind, **attributes: AnyValue) -> Iterator[trace.Span]:
    """Record a piece of work as part of the current run. Outside a run it does nothing.

    What is only known at the end can be set on the span that this returns. Awaiting inside the block is fine. Do not
    ``yield`` from a generator inside it: the code that receives the value would run inside the span.
    """
    leg = _leg.get()
    if leg is None:
        yield trace.INVALID_SPAN
        return
    with _recorded(leg, name, kind, attributes) as recorded:
        yield recorded


class Tracing:
    def __init__(self, path: Path, *, keep_content: bool) -> None:
        """Without ``keep_content``, prompts, answers, query parameters and error messages are not stored."""
        self._store = SpanStore(path, keep_content=keep_content)
        self._provider = TracerProvider(
            sampler=ALWAYS_ON, resource=Resource({"service.name": "blast-radius"}), shutdown_on_exit=False
        )
        self._provider.add_span_processor(self._store)
        self._tracer = self._provider.get_tracer("blast_radius")

    @contextmanager
    def run(self, run_id: str) -> Iterator[None]:
        """Everything traced inside belongs to this run.

        A run is one trace, however often it pauses or the API restarts: the first leg is the root of the tree, and
        every later one hangs below it.
        """
        root = self._store.root(run_id)
        name = "invoke_workflow blast-radius" if root is None else "resume blast-radius"
        context = Context() if root is None else trace.set_span_in_context(trace.NonRecordingSpan(root), Context())
        leg = _Leg(run_id, self._tracer, time.time_ns() - time.perf_counter_ns())
        token = _leg.set(leg)
        try:
            with _recorded(leg, name, "run", {"gen_ai.conversation.id": run_id}, context):
                yield
        finally:
            _leg.reset(token)

    async def spans(self, run_id: str) -> list[Span]:
        """Every span of a run, in the order they started. Spans that are still open have no duration yet."""
        return self._store.spans(run_id)

    async def delete(self, run_id: str) -> None:
        self._store.delete(run_id)

    def close(self) -> None:
        self._provider.shutdown()


@contextmanager
def _recorded(
    leg: _Leg, name: str, kind: Kind, attributes: Mapping[str, AnyValue], context: Context | None = None
) -> Iterator[trace.Span]:
    recorded = leg.tracer.start_span(
        name, context=context, attributes={RUN_ID: leg.run_id, KIND: kind, **attributes}, start_time=leg.now()
    )
    try:
        with trace.use_span(recorded, record_exception=False, set_status_on_exception=False):
            yield recorded
    except BaseException as error:
        # Imported late: it loads most of LangGraph, and everything that reads the graph imports this module.
        from langgraph.errors import GraphBubbleUp

        # LangGraph pauses for the reviewer by raising. That is not a failure. A cancelled step is one.
        if not isinstance(error, GraphBubbleUp):
            recorded.set_status(StatusCode.ERROR)
            recorded.set_attributes({"error.type": type(error).__name__, ERROR_MESSAGE: str(error)})
        raise
    finally:
        recorded.end(leg.now())
