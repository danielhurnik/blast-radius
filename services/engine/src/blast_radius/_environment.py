"""Switches off everything in our dependencies that could talk to the internet.

LangChain and LangSmith read these variables once, when they are first imported, so this runs from the package's
``__init__`` before any other import. A developer who has a LangSmith key in their shell must not end up uploading the
code they index.
"""

from __future__ import annotations

import os

_OFF = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
)
_REMOVE_EXACT = ("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY", "LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT")
# Besides sending the trace away, these could empty it or cut its texts short.
_REMOVE_PREFIX = ("OTEL_",)
_LOOPBACK = "127.0.0.1,localhost,::1"


def quiet_environment(env: dict[str, str] | None = None) -> None:
    """Edit ``env`` (default: this process) in place."""
    target = os.environ if env is None else env
    for name in _OFF:
        target[name] = "false"
    for name in list(target):
        if name.upper() in _REMOVE_EXACT or name.upper().startswith(_REMOVE_PREFIX):
            del target[name]
    # A corporate proxy must not see loopback traffic.
    for name in ("NO_PROXY", "no_proxy"):
        current = target.get(name, "")
        if _LOOPBACK not in current:
            target[name] = f"{current},{_LOOPBACK}" if current else _LOOPBACK
    # Checkpoints hold plain JSON types only; refuse to rebuild arbitrary classes from the checkpoint file.
    target["LANGGRAPH_STRICT_MSGPACK"] = "true"
