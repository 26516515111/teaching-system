"""Owner-scoped task API and durable progress SSE endpoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import StreamingResponse

from teaching_learning.identity.dependencies import CsrfToken, CurrentUser, DbSession
from teaching_learning.shared.audit import emit_audit_event
from teaching_learning.shared.metrics import record_task_dispatch
from teaching_learning.shared.problems import get_request_id
from teaching_learning.tasks.events import iter_progress_events, sse_message
from teaching_learning.tasks.schemas import TaskCreateRequest, TaskResponse
from teaching_learning.tasks.service import (
    InvalidRoleTaskError,
    TaskNotFoundError,
    create_task,
    get_owned_task,
    get_owned_task_detail,
    list_owned_tasks,
)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@router.post("", response_model=TaskResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_task_route(
    request: TaskCreateRequest,
    session: DbSession,
    user: CurrentUser,
    _csrf: CsrfToken,
) -> object:
    try:
        task = await create_task(
            session,
            user,
            course_id=request.course_id,
            task_type=request.task_type,
            input_snapshot=dict(request.input),
        )
        emit_audit_event(
            action="task.create",
            outcome="success",
            actor_id=user.id,
            task_id=task.id,
            request_id=get_request_id(),
        )
        record_task_dispatch(task_type=request.task_type)
        return task
    except InvalidRoleTaskError as error:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from error
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.get("", response_model=list[TaskResponse])
async def list_tasks_route(session: DbSession, user: CurrentUser) -> object:
    return await list_owned_tasks(session, user)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task_route(
    task_id: UUID, session: DbSession, user: CurrentUser
) -> object:
    try:
        return await get_owned_task_detail(session, user, task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.get("/{task_id}/events")
async def stream_task_events(
    task_id: UUID,
    session: DbSession,
    user: CurrentUser,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    try:
        await get_owned_task(session, user, task_id)
    except TaskNotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    try:
        cursor = int(last_event_id or "0")
    except ValueError as error:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "invalid_last_event_id"
        ) from error
    if cursor < 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_last_event_id")

    async def body() -> AsyncIterator[str]:
        async for event in iter_progress_events(task_id, after_event_id=cursor):
            yield sse_message(event)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
