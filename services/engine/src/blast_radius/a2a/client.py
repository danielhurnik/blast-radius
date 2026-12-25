"""Asks Blast Radius the way another agent would. It knows an address and what the agent card there says."""

from __future__ import annotations

from collections.abc import Callable
from uuid import uuid4

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.helpers import get_message_text, get_text_parts, new_data_part, new_text_part
from a2a.types import Message, Role, SendMessageRequest, StreamResponse, SubscribeToTaskRequest, Task, TaskState
from a2a.utils.constants import TERMINAL_TASK_STATES
from a2a.utils.errors import A2AError

from blast_radius.errors import Conflict, Unavailable

_SILENCE_S = 40.0
"""The server sends a sign of life every 15 seconds while nothing else happens."""


async def ask(address: str, ticket: str, *, repository: str | None, say: Callable[[str], None]) -> str:
    """The brief as Markdown, once a person has approved it. That can take as long as people take."""
    parts = [new_text_part(ticket, media_type="text/plain")]
    if repository:
        parts.append(new_data_part({"repository": repository}, media_type="application/json"))
    question = SendMessageRequest(message=Message(message_id=str(uuid4()), role=Role.ROLE_USER, parts=parts))
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(10.0, read=_SILENCE_S)) as http:
            card = await A2ACardResolver(http, address).get_agent_card()
            say(f"found {card.name} {card.version}, which offers: {', '.join(skill.name for skill in card.skills)}")
            client = await create_client(card, client_config=ClientConfig(httpx_client=http))
            task = _Watched(say)
            async for update in client.send_message(question):
                task.take(update)
            while task.state not in TERMINAL_TASK_STATES:  # it waits for a person, or the connection was cut
                async for update in client.subscribe(SubscribeToTaskRequest(id=task.id)):
                    task.take(update)
    except A2AError as error:
        raise Unavailable(error.message) from error
    if task.state != TaskState.TASK_STATE_COMPLETED:
        raise Conflict(task.said)
    return task.brief


class _Watched:
    """The task as far as the updates tell."""

    def __init__(self, say: Callable[[str], None]) -> None:
        self.id = ""
        self.state = TaskState.TASK_STATE_UNSPECIFIED
        self.said = ""
        self.brief = ""
        self._say = say

    def take(self, update: StreamResponse) -> None:
        task = Task()
        match update.WhichOneof("payload"):
            case "task":
                task = update.task
                self.id = task.id
            case "status_update":
                task.status.CopyFrom(update.status_update.status)
            case "artifact_update":
                task.artifacts.append(update.artifact_update.artifact)
        for artifact in task.artifacts:
            self.brief = "\n".join(get_text_parts(artifact.parts))
        if task.HasField("status"):
            said = get_message_text(task.status.message)
            if (task.status.state, said) != (self.state, self.said):
                name = TaskState.Name(task.status.state).removeprefix("TASK_STATE_").replace("_", " ").lower()
                self._say(f"{name:<14} {said}")
            self.state, self.said = task.status.state, said
