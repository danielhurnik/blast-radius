"""Blast Radius as an agent that other agents can ask, over version 1.0 of the A2A protocol (https://a2a-protocol.org).

An A2A task is a run, seen from outside. Nothing is stored twice: state, progress and result come from the run itself,
so a task survives a restart, and a caller that subscribes again misses nothing.

Another agent can ask for a brief, wait for it and cancel it. It cannot approve one. A brief that is ready puts the task
into the state "input required", the input is a person's decision on the page, and only then is the brief handed over.
"""

from __future__ import annotations

import os
from collections.abc import Callable

# The SDK reads this when it is imported. Its own spans describe its inner workings and would only bury ours.
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from starlette.routing import Route

from blast_radius.a2a.card import RPC_PATH, agent_card
from blast_radius.a2a.tasks import RunsAsTasks
from blast_radius.services import Services


def a2a_routes(services: Callable[[], Services], address: str) -> list[Route]:
    """``services`` is a function, because the routes exist before anything has been opened."""
    return [
        *create_agent_card_routes(agent_card(address)),
        *create_jsonrpc_routes(RunsAsTasks(services, address), rpc_url=RPC_PATH),
    ]
