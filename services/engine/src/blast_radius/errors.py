"""Errors that a user can do something about.

Each one carries a stable code (the API returns it, tests match on it), an HTTP status and a sentence that says what
to do next. Anything else that escapes is a bug and is reported as one.
"""

from __future__ import annotations


class BlastError(Exception):
    code = "internal"
    status = 500

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFound(BlastError):
    code = "not_found"
    status = 404


class Invalid(BlastError):
    code = "invalid"
    status = 422


class Conflict(BlastError):
    code = "conflict"
    status = 409


class StaleSignoff(Conflict):
    """The decision was made on a brief that is no longer the pending one."""

    code = "stale_signoff"


class Unavailable(BlastError):
    """A local service (Neo4j, Ollama) or a model is missing."""

    code = "unavailable"
    status = 503


class NonLocalAddress(BlastError):
    code = "non_local_address"
    status = 500


class IngestFailed(BlastError):
    code = "ingest_failed"
    status = 422


class ModelOutputInvalid(BlastError):
    """The model did not return what the schema asked for, even after a retry."""

    code = "model_output_invalid"
    status = 502
