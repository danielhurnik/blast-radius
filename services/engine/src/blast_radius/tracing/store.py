"""Keeps spans in a SQLite file of their own.

A row is written when a span starts and completed when it ends. OpenTelemetry's exporters only see spans that have
ended, and a model call that takes a minute would be invisible for that minute.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from opentelemetry.context import Context
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
from opentelemetry.sdk.trace import Span as LiveSpan
from opentelemetry.trace import SpanContext, StatusCode, TraceFlags, format_span_id, format_trace_id

from blast_radius.models.domain import Span

log = logging.getLogger(__name__)

RUN_ID = "blast_radius.run_id"
KIND = "blast_radius.kind"
"""Every span carries these two attributes. In the file they are columns."""

PROMPT = "gen_ai.input.messages"
ANSWER = "gen_ai.output.messages"
QUERY_PARAMETER = "db.query.parameter."
ERROR_MESSAGE = "exception.message"
_CONTENT = (PROMPT, ANSWER, QUERY_PARAMETER, ERROR_MESSAGE)
"""What can quote a ticket, a repository or a model. An error message can do that too."""

MAX_TEXT = 30_000
"""Characters kept per text: enough for a whole prompt, since the model's window holds less than that."""

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spans (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL UNIQUE,
    parent_id TEXT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    start_ns INTEGER NOT NULL,
    end_ns INTEGER,
    status TEXT NOT NULL,
    attributes TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS spans_by_run ON spans (run_id);
"""

# A process that was killed could not write the end of its spans. The last sign of life of the run is the best guess.
_CLOSE_ABANDONED = """
UPDATE spans SET
    status = 'error',
    attributes = json_set(attributes, '$."error.type"', 'ProcessEnded'),
    end_ns = (SELECT max(coalesce(other.end_ns, other.start_ns)) FROM spans AS other WHERE other.run_id = spans.run_id)
WHERE end_ns IS NULL
"""


class SpanStore(SpanProcessor):
    """Opening the file closes the spans an earlier process left open, so only one process may have it open."""

    def __init__(self, path: Path, *, keep_content: bool) -> None:
        self._keep_content = keep_content
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        try:
            self._conn.row_factory = sqlite3.Row
            for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=5000", "secure_delete=ON"):
                self._conn.execute(f"PRAGMA {pragma}")
            self._conn.executescript(_SCHEMA)
            self._conn.execute(_CLOSE_ABANDONED)
        except BaseException:
            self._conn.close()
            raise

    # -- called by OpenTelemetry --------------------------------------------------------------------------------------

    def on_start(self, span: LiveSpan, parent_context: Context | None = None) -> None:
        context = span.get_span_context()
        attributes = span.attributes or {}
        self._write(
            "INSERT INTO spans (run_id, trace_id, span_id, parent_id, name, kind, start_ns, status, attributes)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)",
            (
                attributes[RUN_ID],
                format_trace_id(context.trace_id),
                format_span_id(context.span_id),
                format_span_id(span.parent.span_id) if span.parent else None,
                span.name,
                attributes[KIND],
                span.start_time,
                self._stored(attributes),
            ),
        )

    def on_end(self, span: ReadableSpan) -> None:
        status = "error" if span.status.status_code is StatusCode.ERROR else "ok"
        self._write(
            "UPDATE spans SET end_ns = ?, status = ?, attributes = ? WHERE span_id = ?",
            (span.end_time, status, self._stored(span.attributes or {}), format_span_id(span.context.span_id)),
        )

    def shutdown(self) -> None:
        with self._lock:
            self._conn.close()

    # -- called by us -------------------------------------------------------------------------------------------------

    def root(self, run_id: str) -> SpanContext | None:
        """The first span of a run, in a form that a later span can take as its parent."""
        rows = self._read("SELECT trace_id, span_id FROM spans WHERE run_id = ? AND parent_id IS NULL", run_id)
        if not rows:
            return None
        return SpanContext(
            trace_id=int(rows[0]["trace_id"], 16),
            span_id=int(rows[0]["span_id"], 16),
            is_remote=True,
            trace_flags=TraceFlags(TraceFlags.SAMPLED),
        )

    def spans(self, run_id: str) -> list[Span]:
        return [_span(row) for row in self._read("SELECT * FROM spans WHERE run_id = ? ORDER BY id", run_id)]

    def delete(self, run_id: str) -> None:
        """Nothing of it stays readable in the files: SQLite overwrites the rows and empties its write-ahead log."""
        with self._lock:
            self._conn.execute("DELETE FROM spans WHERE run_id = ?", (run_id,))
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _read(self, sql: str, run_id: str) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, (run_id,)).fetchall()

    def _write(self, sql: str, values: Sequence[Any]) -> None:
        try:
            with self._lock:
                self._conn.execute(sql, values)
        except sqlite3.Error as error:
            # The trace describes the run. It must never be the reason why one fails.
            log.warning("A span could not be stored: %s", error)

    def _stored(self, attributes: Mapping[str, Any]) -> str:
        kept = {
            name: _clip(value)
            for name, value in attributes.items()
            if name not in (RUN_ID, KIND) and (self._keep_content or not name.startswith(_CONTENT))
        }
        return json.dumps(kept, ensure_ascii=False)


def _clip(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else f"{value[:MAX_TEXT]}... {len(value) - MAX_TEXT} more characters"
    if isinstance(value, Mapping):
        return {key: _clip(item) for key, item in value.items()}
    if isinstance(value, Sequence):
        return [_clip(item) for item in value]
    return value


def _span(row: sqlite3.Row) -> Span:
    return Span(
        span_id=row["span_id"],
        parent_id=row["parent_id"],
        trace_id=row["trace_id"],
        run_id=row["run_id"],
        name=row["name"],
        kind=row["kind"],
        started_at=_EPOCH + timedelta(microseconds=row["start_ns"] / 1000),
        ms=None if row["end_ns"] is None else (row["end_ns"] - row["start_ns"]) / 1e6,
        status=row["status"],
        attributes=json.loads(row["attributes"]),
    )
