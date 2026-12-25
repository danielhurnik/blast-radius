"""Answers A2A requests from the runs. See the package for the idea."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import aclosing, contextmanager
from datetime import datetime
from typing import NoReturn

from a2a.helpers import get_data_parts, get_text_parts, new_data_part, new_text_message, new_text_part
from a2a.server.context import ServerCallContext
from a2a.server.events.event_queue import Event
from a2a.server.request_handlers import RequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCard,
    Artifact,
    CancelTaskRequest,
    DeleteTaskPushNotificationConfigRequest,
    GetExtendedAgentCardRequest,
    GetTaskPushNotificationConfigRequest,
    GetTaskRequest,
    ListTaskPushNotificationConfigsRequest,
    ListTaskPushNotificationConfigsResponse,
    ListTasksRequest,
    ListTasksResponse,
    Message,
    SendMessageRequest,
    SubscribeToTaskRequest,
    Task,
    TaskArtifactUpdateEvent,
    TaskPushNotificationConfig,
    TaskState,
    TaskStatus,
    TaskStatusUpdateEvent,
)
from a2a.utils.constants import INTERRUPTED_TASK_STATES, TERMINAL_TASK_STATES
from a2a.utils.errors import (
    ContentTypeNotSupportedError,
    InternalError,
    InvalidParamsError,
    PushNotificationNotSupportedError,
    TaskNotCancelableError,
    TaskNotFoundError,
    UnsupportedOperationError,
)
from a2a.utils.proto_utils import validate_proto_required_fields
from pydantic import ValidationError

from blast_radius.agent.brief import to_markdown
from blast_radius.errors import BlastError, Conflict, Invalid, NotFound
from blast_radius.models.api import MAX_TICKET_CHARS, CreateRunRequest
from blast_radius.models.domain import Brief, RunDetail, RunStatus, SnapshotSummary
from blast_radius.models.events import TERMINAL_EVENTS
from blast_radius.services import Services
from blast_radius.terminal import event_line

_LOOK_AGAIN_S = 10.0

_STATES: dict[RunStatus, TaskState] = {
    "queued": TaskState.TASK_STATE_SUBMITTED,
    "running": TaskState.TASK_STATE_WORKING,
    "awaiting_signoff": TaskState.TASK_STATE_INPUT_REQUIRED,
    "approved": TaskState.TASK_STATE_COMPLETED,
    "closed": TaskState.TASK_STATE_REJECTED,
    "failed": TaskState.TASK_STATE_FAILED,
    "cancelled": TaskState.TASK_STATE_CANCELED,
}


class RunsAsTasks(RequestHandler):
    def __init__(self, services: Callable[[], Services], page: str) -> None:
        self._services = services
        self._page = page

    # -- asking -------------------------------------------------------------------------------------------------------

    async def on_message_send(self, params: SendMessageRequest, context: ServerCallContext) -> Task | Message:
        run = await self._start(params)
        if not params.configuration.return_immediately:
            await self._services().runner.wait(run.id)
            run = await self._run(run.id)
        return self._task(run)

    async def on_message_send_stream(
        self, params: SendMessageRequest, context: ServerCallContext
    ) -> AsyncGenerator[Event]:
        run = await self._start(params)
        task = self._task(run)
        yield task
        if not _rests(task):
            async with aclosing(self._follow(run)) as events:
                async for event in events:
                    yield event

    async def on_subscribe_to_task(
        self, params: SubscribeToTaskRequest, context: ServerCallContext
    ) -> AsyncGenerator[Event]:
        run = await self._run(params.id)
        task = self._task(run)
        if task.status.state in TERMINAL_TASK_STATES:
            raise UnsupportedOperationError(message="This task has ended. Get it to see how.")
        yield task
        async with aclosing(self._follow(run)) as events:
            async for event in events:
                yield event

    # -- looking and stopping -----------------------------------------------------------------------------------------

    async def on_get_task(self, params: GetTaskRequest, context: ServerCallContext) -> Task | None:
        return self._task(await self._run(params.id))

    async def on_list_tasks(self, params: ListTasksRequest, context: ServerCallContext) -> ListTasksResponse:
        page = InMemoryTaskStore()  # knows the protocol's filters, order and page tokens
        for run in await self._services().runs.of_kind("a2a"):
            await page.save(self._task(run), context)
        return await page.list(params, context)

    async def on_cancel_task(self, params: CancelTaskRequest, context: ServerCallContext) -> Task | None:
        run = await self._run(params.id)
        try:
            await self._services().runner.cancel(run.id, actor="a2a")
        except Conflict as error:
            raise TaskNotCancelableError(message=error.message) from error
        return self._task(await self._run(run.id))

    # -- what this agent does not offer, as its card says -------------------------------------------------------------

    async def on_get_extended_agent_card(
        self, params: GetExtendedAgentCardRequest, context: ServerCallContext
    ) -> AgentCard:
        raise UnsupportedOperationError(message="There is only the public card.")

    async def on_create_task_push_notification_config(
        self, params: TaskPushNotificationConfig, context: ServerCallContext
    ) -> TaskPushNotificationConfig:
        raise PushNotificationNotSupportedError

    async def on_get_task_push_notification_config(
        self, params: GetTaskPushNotificationConfigRequest, context: ServerCallContext
    ) -> TaskPushNotificationConfig:
        raise PushNotificationNotSupportedError

    async def on_list_task_push_notification_configs(
        self, params: ListTaskPushNotificationConfigsRequest, context: ServerCallContext
    ) -> ListTaskPushNotificationConfigsResponse:
        raise PushNotificationNotSupportedError

    async def on_delete_task_push_notification_config(
        self, params: DeleteTaskPushNotificationConfigRequest, context: ServerCallContext
    ) -> None:
        raise PushNotificationNotSupportedError

    # -- from messages to runs ----------------------------------------------------------------------------------------

    async def _start(self, params: SendMessageRequest) -> RunDetail:
        validate_proto_required_fields(params)
        message = params.message
        if message.task_id:
            await self._refuse_reply(message)
        if message.context_id:
            raise InvalidParamsError(message="Every ticket is a conversation of its own. Leave out the contextId.")
        services = self._services()
        if not services.is_up:
            raise InternalError(message="Blast Radius is still starting. Try again in a moment.")
        ticket, repository = _read(message)
        snapshot = _choose(await services.snapshots.all(), repository)
        try:
            request = CreateRunRequest(snapshot=snapshot.id, ticket=ticket)
        except ValidationError as error:
            raise InvalidParamsError(
                message=f"A ticket needs at least 8 and at most {MAX_TICKET_CHARS} characters of text."
            ) from error
        with _in_the_words_of_a2a():
            run = await services.runner.submit(request, actor="a2a")
        return await self._run(run.id)

    async def _refuse_reply(self, message: Message) -> NoReturn:
        run = await self._run(message.task_id)
        if message.context_id and message.context_id != run.id:
            raise InvalidParamsError(message="The taskId and the contextId do not belong together.")
        if run.status == "awaiting_signoff":
            raise UnsupportedOperationError(message=f"Only a person can decide about a brief, at {self._address(run)}.")
        raise UnsupportedOperationError(message="A ticket cannot be changed. Send it again without a taskId.")

    async def _run(self, task_id: str) -> RunDetail:
        """Only runs that came in this way. What people ask on the page is none of another agent's business."""
        try:
            run = await self._services().runs.detail(task_id)
        except NotFound as error:
            raise TaskNotFoundError from error
        if run.kind != "a2a":
            raise TaskNotFoundError
        return run

    # -- from runs to tasks -------------------------------------------------------------------------------------------

    async def _follow(self, run: RunDetail) -> AsyncGenerator[Event]:
        """What happens after ``run`` was read, until it waits for a person or has ended."""
        services, seen = self._services(), run.last_seq
        while not services.hub.closing:
            version = services.hub.version  # before reading the log, or a wake-up in between would be lost
            events = await services.runs.events(run.id, after=seen)
            for event in events:
                seen = event.seq
                line = None if _is_rest(event.type) else event_line(event)
                if line:
                    status = _status(TaskState.TASK_STATE_WORKING, line, event.ts)
                    yield TaskStatusUpdateEvent(task_id=run.id, context_id=run.id, status=status)
            if any(_is_rest(event.type) for event in events):
                task = self._task(await self._run(run.id))
                if _rests(task):  # otherwise somebody has decided in the meantime, and there is more to follow
                    for artifact in task.artifacts:
                        yield TaskArtifactUpdateEvent(
                            task_id=run.id, context_id=run.id, artifact=artifact, last_chunk=True
                        )
                    yield TaskStatusUpdateEvent(task_id=run.id, context_id=run.id, status=task.status)
                    return
            if not events:
                await services.hub.wait(version, _LOOK_AGAIN_S)

    def _task(self, run: RunDetail) -> Task:
        approved = run.brief if run.status == "approved" else None
        return Task(
            id=run.id,
            context_id=run.id,
            status=_status(_STATES[run.status], self._explain(run), run.updated_at),
            artifacts=[_artifact(approved)] if approved else [],
        )

    def _explain(self, run: RunDetail) -> str:
        match run.status:
            case "queued":
                return "Waiting for its turn. Tickets are worked on one at a time."
            case "running":
                return "Working on it."
            case "awaiting_signoff":
                return f"The brief is ready. A person has to approve it or send it back at {self._address(run)}."
            case "approved":
                return "The brief has been approved."
            case "closed":
                return "The brief was sent back as often as that is possible. There is no approved version."
            case "failed":
                return run.error or "The run has failed."
            case "cancelled":
                return "The run was cancelled."

    def _address(self, run: RunDetail) -> str:
        return f"{self._page}/runs/{run.id}"


def _read(message: Message) -> tuple[str, str | None]:
    """The ticket, and the repository if one is named."""
    if any(part.WhichOneof("content") not in ("text", "data") for part in message.parts):
        raise ContentTypeNotSupportedError(message="Send the ticket as text, not as a file.")
    repository = None
    for data in get_data_parts(message.parts):
        if not isinstance(data, dict) or data.keys() != {"repository"} or not isinstance(data["repository"], str):
            raise InvalidParamsError(message='The only data this agent knows is {"repository": "<name>"}.')
        repository = data["repository"]
    return "\n\n".join(get_text_parts(message.parts)), repository


def _choose(indexed: list[SnapshotSummary], repository: str | None) -> SnapshotSummary:
    """``indexed`` starts with the newest."""
    names = sorted({snapshot.name for snapshot in indexed})
    if not names:
        raise InvalidParamsError(message="No repository is indexed yet. A person has to add one on the page.")
    if repository is None and len(names) == 1:
        return indexed[0]
    for snapshot in indexed:
        if repository in (snapshot.name, snapshot.id):
            return snapshot
    raise InvalidParamsError(
        message=f'Name one of these with a data part {{"repository": "<name>"}}: {", ".join(names)}.'
    )


@contextmanager
def _in_the_words_of_a2a() -> Iterator[None]:
    try:
        yield
    except (Invalid, NotFound) as error:
        raise InvalidParamsError(message=error.message) from error
    except BlastError as error:
        raise InternalError(message=error.message) from error


def _is_rest(event_type: str) -> bool:
    return event_type == "signoff.requested" or event_type in TERMINAL_EVENTS


def _rests(task: Task) -> bool:
    return task.status.state in TERMINAL_TASK_STATES | INTERRUPTED_TASK_STATES


def _status(state: TaskState, text: str, at: datetime) -> TaskStatus:
    status = TaskStatus(state=state, message=new_text_message(text, media_type="text/plain"))
    status.timestamp.FromDatetime(at)
    return status


def _artifact(brief: Brief) -> Artifact:
    return Artifact(
        artifact_id="brief",
        name="impact-brief",
        parts=[
            new_data_part(brief.model_dump(mode="json"), media_type="application/json"),
            new_text_part(to_markdown(brief), media_type="text/markdown"),
        ],
        metadata={"revision": brief.revision, "sha256": brief.sha256},
    )
